import asyncio
import logging
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from starlette.exceptions import HTTPException as StarletteHTTPException

from licensing_api.config import UserPool, settings
from licensing_api.errors import (
    AppError,
    app_error_handler,
    http_exception_handler,
    validation_error_handler,
)
from licensing_api.identity import create_identity_provider
from licensing_api.logging_config import LOG_CONFIG, configure_logging
from licensing_api.migrations import run_migrations
from licensing_api.repo.base import utc_now
from licensing_api.request_logger import (
    RequestIdMiddleware,
    RequestLoggingMiddleware,
    UnhandledExceptionMiddleware,
)
from licensing_api.routes import api
from licensing_api.storage import create_storage
from licensing_api.stripe_payments import create_stripe_payments


# Not covered by tests: it needs a collector to send to, and tests run with OpenTelemetry off.
def _configure_otel(app: FastAPI) -> None:  # pragma: no cover
    """Send traces of every request and database query, and metrics, to the OpenTelemetry collector.

    In AWS the collector is the AWS Distro for OpenTelemetry (ADOT), which runs as a second
    container in the same task as the API. The collector forwards traces to AWS X-Ray and
    metrics to CloudWatch.

    The imports are inside the function so that local development and tests, where
    ``otel_enabled`` is False, do not pay their cost.
    """
    from opentelemetry import metrics as otel_metrics
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.asyncpg import AsyncPGInstrumentor
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create(
        {
            'service.name': 'licensing-api',
            'deployment.environment': settings.environment.lower(),
        }
    )

    trace_exporter = OTLPSpanExporter(endpoint=settings.otel_collector_endpoint, insecure=True)
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(BatchSpanProcessor(trace_exporter))
    trace.set_tracer_provider(tracer_provider)

    # Metrics land in the LicensingAPI namespace.
    metric_exporter = OTLPMetricExporter(endpoint=settings.otel_collector_endpoint, insecure=True)
    reader = PeriodicExportingMetricReader(metric_exporter, export_interval_millis=60_000)
    meter_provider = MeterProvider(resource=resource, metric_readers=[reader])
    otel_metrics.set_meter_provider(meter_provider)

    AsyncPGInstrumentor().instrument()

    # After the providers above, so it uses them.
    FastAPIInstrumentor.instrument_app(app)

    logger.info('OpenTelemetry configured', extra={'endpoint': settings.otel_collector_endpoint})


configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Run migrations, then hold the database engine for the app's lifetime and dispose of it on shutdown.

    Migrations run in a thread because yoyo is synchronous.
    """
    logger.info('Starting up', extra={'settings': settings})
    await asyncio.to_thread(run_migrations)

    engine = create_async_engine(
        settings.db_url, pool_pre_ping=True, connect_args=settings.db_connect_args
    )
    app.state.session_factory = async_sessionmaker(engine, expire_on_commit=False)
    app.state.db_engine = engine
    app.state.storage = create_storage(settings)
    app.state.pa_identity = create_identity_provider(settings, UserPool.PA)
    payments = create_stripe_payments(settings)
    app.state.payment_provider = payments
    app.state.started_at = utc_now()
    # Uptime counts on the monotonic clock, which a wall-clock adjustment cannot move.
    app.state.started_monotonic = time.monotonic()

    yield
    await payments.aclose()
    await engine.dispose()


app = FastAPI(
    title='PA Compact Licensing API',
    description='APIs supporting the PA Compact Commission Data System',
    docs_url='/docs',
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
)
app.add_middleware(RequestLoggingMiddleware)
app.add_middleware(UnhandledExceptionMiddleware)
# Added last, so it runs first: the request ID is set before the request is logged, and is on
# every response, including a 500.
app.add_middleware(RequestIdMiddleware)

# Starlette types a handler as taking any Exception, so the type checker rejects these three,
# which each take the one exception they are registered for.
app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
# Registered for Starlette's HTTPException, the parent of FastAPI's: the framework raises the
# parent itself when no route matches a request, and a handler for FastAPI's class would miss it.
app.add_exception_handler(StarletteHTTPException, http_exception_handler)  # type: ignore[arg-type]
app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]

app.include_router(api)

# Only the deployed API sends traces and metrics, to the collector container beside it. Tests
# and local runs leave this off.
if settings.otel_enabled:  # pragma: no cover
    _configure_otel(app)

if __name__ == '__main__':
    uvicorn.run(
        app,
        host='0.0.0.0',
        port=settings.api_port,
        log_level=settings.log_level.lower(),
        log_config=LOG_CONFIG,
    )

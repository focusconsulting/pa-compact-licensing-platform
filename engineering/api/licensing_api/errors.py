from enum import StrEnum

from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException


class ErrorCode(StrEnum):
    """The machine-readable ``code`` in every error response."""

    InvalidToken = 'INVALID_TOKEN'
    MfaRequired = 'MFA_REQUIRED'
    UserNotFound = 'USER_NOT_FOUND'
    UserInactive = 'USER_INACTIVE'
    UserExists = 'USER_EXISTS'
    Forbidden = 'FORBIDDEN'
    NotFound = 'NOT_FOUND'
    DocumentNotClean = 'DOCUMENT_NOT_CLEAN'
    DocumentScanNotFinished = 'DOCUMENT_SCAN_NOT_FINISHED'
    ApplicationOpen = 'APPLICATION_OPEN'
    AlreadyEligible = 'ALREADY_ELIGIBLE'
    VerifiedByState = 'VERIFIED_BY_STATE'
    LinkedToAnotherPa = 'LINKED_TO_ANOTHER_PA'
    LicenseNotOnRecord = 'LICENSE_NOT_ON_RECORD'
    InvalidTransition = 'INVALID_TRANSITION'
    CheckoutAlreadyPaid = 'CHECKOUT_ALREADY_PAID'
    PaymentProviderUnavailable = 'PAYMENT_PROVIDER_UNAVAILABLE'
    CheckoutTotalTooSmall = 'CHECKOUT_TOTAL_TOO_SMALL'
    InvalidSignature = 'INVALID_SIGNATURE'
    StateNotLive = 'STATE_NOT_LIVE'
    NotEligibleForPrivileges = 'NOT_ELIGIBLE_FOR_PRIVILEGES'
    StateNotAvailable = 'STATE_NOT_AVAILABLE'
    AttestationsOutOfDate = 'ATTESTATIONS_OUT_OF_DATE'
    ValidationError = 'VALIDATION_ERROR'
    # A code that is wrong or has expired. One code for both, so the answer gives nothing away.
    CodeInvalid = 'CODE_INVALID'
    # Sent by the web firewall past its rate limit (waf.tf), and by a route that limits how
    # often one person may call it.
    RateLimited = 'RATE_LIMITED'
    HttpError = 'HTTP_ERROR'
    InternalError = 'INTERNAL_ERROR'


class ErrorResponse(BaseModel):
    """``{"code": ..., "details": [...]}``: the body of every error response."""

    code: ErrorCode
    details: list[str]


class AppError(HTTPException):
    """Application error with a machine-readable code and a list of detail messages."""

    def __init__(self, status_code: int, code: ErrorCode, details: list[str]) -> None:
        super().__init__(status_code=status_code)
        self.code = code
        self.details = details


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    """Render an ``AppError`` as an ``ErrorResponse`` with its status code."""
    return JSONResponse(
        status_code=exc.status_code,
        content=ErrorResponse(code=exc.code, details=exc.details).model_dump(),
    )


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Render any other HTTP error as an ``ErrorResponse`` with its status code.

    These are the errors the framework raises itself, such as the 404 for a path no route matches.
    """
    detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
    return JSONResponse(
        status_code=exc.status_code,
        content=ErrorResponse(code=ErrorCode.HttpError, details=[detail]).model_dump(),
        headers=getattr(exc, 'headers', None),
    )


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Render a request validation failure as a 422 ``ErrorResponse``, one ``location: message`` detail per error."""
    details = [f'{".".join(str(loc) for loc in e["loc"])}: {e["msg"]}' for e in exc.errors()]
    return JSONResponse(
        status_code=422,
        content=ErrorResponse(code=ErrorCode.ValidationError, details=details).model_dump(),
    )

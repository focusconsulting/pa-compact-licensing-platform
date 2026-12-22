# Local tooling only: never built for or deployed to AWS.
FROM python:3.13-slim
COPY stripe_mock.py /app/stripe_mock.py
HEALTHCHECK --interval=1s --timeout=2s --retries=30 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8081/health')"]
CMD ["python", "-u", "/app/stripe_mock.py"]

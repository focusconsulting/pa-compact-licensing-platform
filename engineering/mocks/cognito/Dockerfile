# Local tooling only: never built for or deployed to AWS.
# The -compat image has Python and boto3, which the startup script (create_local_pool.py) uses.
FROM floci/floci:2.7.0-compat@sha256:37d3f5ecd1b47105303d609a7aa51a41a0514e0805fc5ff384733a8c2cf9e70a
COPY users.json totp.py health_check.py /opt/local-cognito/
# Floci runs the scripts in ready.d once it is ready to answer requests.
COPY create_local_pool.py /etc/floci/init/ready.d/10-create-local-pool.py
ENV PYTHONPATH=/opt/local-cognito
# Healthy once the startup script has finished: checked every 2 seconds for up to 2 minutes, the
# limit that FLOCI_INIT_HOOKS_TIMEOUT_SECONDS in engineering/api/docker-compose.yaml gives the script.
HEALTHCHECK --interval=2s --timeout=2s --retries=60 CMD python3 /opt/local-cognito/health_check.py || exit 1

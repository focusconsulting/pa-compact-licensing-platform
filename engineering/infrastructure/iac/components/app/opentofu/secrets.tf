resource "aws_secretsmanager_secret" "cognito_config" {
  name       = "${var.environment_name}-cognito-config"
  kms_key_id = aws_kms_key.data.arn
}

# Every secret value in this module is write-only (secret_string_wo): OpenTofu sends
# the value to AWS and never reads it back. The read-only role that plans pull
# requests therefore needs no permission to read secrets. Because a write-only value
# is never compared with what is stored, a change to one takes effect only when its
# secret_string_wo_version number is increased.
resource "aws_secretsmanager_secret_version" "cognito_config_version" {
  secret_id                = aws_secretsmanager_secret.cognito_config.id
  secret_string_wo_version = 2
  secret_string_wo = jsonencode({
    user_pool_id    = aws_cognito_user_pool.main.id
    client_id       = aws_cognito_user_pool_client.web.id
    pa_user_pool_id = aws_cognito_user_pool.pa.id
    pa_client_id    = aws_cognito_user_pool_client.pa_web.id
    region          = var.aws_region
  })
}

# Create the secret in AWS Secrets Manager
resource "aws_secretsmanager_secret" "db_credentials" {
  name       = "${var.environment_name}-db-credentials"
  kms_key_id = aws_kms_key.data.arn
}

# The master password is generated here and lives in Secrets Manager (and the
# encrypted state). To rotate it, bump db_credentials_version's
# secret_string_wo_version and replace the password in one apply:
#   tofu apply -replace=random_password.db_master
# then force a new ECS deployment so tasks pick up the new secret.
resource "random_password" "db_master" {
  length  = 32
  special = true
  # RDS rejects '/', '@', '"' and spaces in master passwords.
  override_special = "!#$%^&*()-_=+[]{}<>:?"
}

# Store the secret values (DB Username & Password)
resource "aws_secretsmanager_secret_version" "db_credentials_version" {
  secret_id                = aws_secretsmanager_secret.db_credentials.id
  secret_string_wo_version = 1
  secret_string_wo = jsonencode({
    username = var.db_username
    password = random_password.db_master.result
  })
}

# FSMB issues the PDC client ID and secret; they are never in OpenTofu or its state. This version
# holds empty values so the Worker starts before they arrive. Set the real ones with
#   aws secretsmanager put-secret-value --secret-id <environment>-fsmb-credentials \
#     --secret-string '{"client_id":"...","client_secret":"..."}'
# then force a new Worker deployment. OpenTofu never compares a write-only value, so it keeps them.
resource "aws_secretsmanager_secret" "fsmb_credentials" {
  name = "${var.environment_name}-fsmb-credentials"
}

resource "aws_secretsmanager_secret_version" "fsmb_credentials_placeholder" {
  secret_id                = aws_secretsmanager_secret.fsmb_credentials.id
  secret_string_wo_version = 1
  secret_string_wo         = jsonencode({ client_id = "", client_secret = "" })
}

# The API's Stripe key and webhook signing secret are never in OpenTofu or its state. This version
# holds empty values; `just stripe-setup <environment>` (engineering/api) writes webhook_secret
# when it creates the webhook endpoint, and a person with access to the AWS account puts the
# restricted key in secret_key.
resource "aws_secretsmanager_secret" "stripe_credentials" {
  name = "${var.environment_name}-stripe-credentials"
}

resource "aws_secretsmanager_secret_version" "stripe_credentials_placeholder" {
  secret_id                = aws_secretsmanager_secret.stripe_credentials.id
  secret_string_wo_version = 1
  secret_string_wo         = jsonencode({ secret_key = "", webhook_secret = "" })
}

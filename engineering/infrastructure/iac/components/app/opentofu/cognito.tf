resource "aws_iam_role" "cognito_user_import" {
  name = "${var.environment_name}-cognito-user-import"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "cognito-idp.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "cognito_user_import_logs" {
  name = "cloudwatch-logs"
  role = aws_iam_role.cognito_user_import.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "logs:CreateLogGroup",
        "logs:CreateLogStream",
        "logs:DescribeLogGroups",
        "logs:DescribeLogStreams",
        "logs:PutLogEvents",
        "logs:GetLogEvents",
        "logs:FilterLogEvents",
      ]
      Resource = "arn:aws:logs:${data.aws_region.current.region}:*:log-group:/aws/cognito/*"
    }]
  })
}

resource "aws_cognito_user_pool" "main" {
  name = "${var.environment_name}-licensing"

  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  # Staff accounts are created by the Worker, never by signing up. Cognito emails the new user
  # a temporary password with this wording.
  admin_create_user_config {
    allow_admin_create_user_only = true

    invite_message_template {
      email_subject = "Your PA Compact Data System account"
      email_message = <<-EOT
        <p>An account has been created for you in the PA Compact Data System.</p>
        <p>Your username is {username} and your temporary password is {####}</p>
        <p>Sign in at <a href="https://${var.dns_name}">https://${var.dns_name}</a> within 7 days.
        You will choose a new password, then set up an authenticator app, such as Google
        Authenticator or Microsoft Authenticator, which gives you a code at every sign-in.</p>
      EOT
      # The pool sends no text messages, but Cognito rejects a template whose text message is
      # empty, and an empty one is what OpenTofu's AWS provider sends when this is left out.
      sms_message = "Your PA Compact Data System username is {username} and temporary password is {####}"
    }
  }

  # Cognito sends through SES, from the address the Worker's email comes from (ses.tf).
  # Cognito accepts custom invitation wording only when it sends through SES, and its own
  # sender is limited to 50 emails a day.
  email_configuration {
    email_sending_account = "DEVELOPER"
    source_arn            = aws_sesv2_email_identity.domain.arn
    from_email_address    = "no-reply@${local.email_domain}"
  }

  # Every sign-in needs a code from an authenticator app. A user without one is asked to add one
  # at their next sign-in. The API also refuses a token that does not show the code was given.
  mfa_configuration = "ON"
  software_token_mfa_configuration {
    enabled = true
  }

  password_policy {
    minimum_length                   = 12
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = false
    temporary_password_validity_days = 7
  }
}

resource "aws_cognito_user_pool_client" "web" {
  name         = "${var.environment_name}-licensing-web"
  user_pool_id = aws_cognito_user_pool.main.id

  generate_secret                      = false
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email", "profile"]

  callback_urls = [local.cognito_callback_url]
  logout_urls   = [local.cognito_logout_url]

  supported_identity_providers = ["COGNITO"]

  # Minutes a sign-in may take between steps, the longest Cognito allows (its default is 3), so a
  # new user has time to install an authenticator app and scan the code.
  auth_session_validity = 15

  explicit_auth_flows = [
    "ALLOW_USER_SRP_AUTH", # used by amazon-cognito-identity-js in the browser
    "ALLOW_REFRESH_TOKEN_AUTH",
  ]
}

# The Worker creates staff in the pool and removes a user's authenticator when it is reset.
# The API, the Worker, and the jobs share this task role, but only the Worker makes these calls.
resource "aws_iam_role_policy" "ecs_task_cognito" {
  name = "${var.environment_name}-${local.application_name}-cognito-policy"
  role = aws_iam_role.ecs_task_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "cognito-idp:AdminCreateUser",
        "cognito-idp:AdminGetUser",
        "cognito-idp:AdminDeleteSoftwareToken",
      ]
      Resource = aws_cognito_user_pool.main.arn
    }]
  })
}

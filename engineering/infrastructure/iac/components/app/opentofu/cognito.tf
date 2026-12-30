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

# Staff and PAs sign in on separate pools; the API gives a PA-pool account only the PA role.
# Both pools send email the same way and ask for the same passwords, and their app clients have
# the same sign-in rules and token lifetimes.
locals {
  cognito_email_configuration = {
    email_sending_account = "DEVELOPER"
    source_arn            = aws_sesv2_email_identity.domain.arn
    from_email_address    = "no-reply@${local.email_domain}"
  }

  cognito_password_policy = {
    minimum_length                   = 12
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = false
    temporary_password_validity_days = 7
  }

  cognito_app_client_settings = {
    # Minutes a sign-in may take between steps, the longest Cognito allows (its default is 3), so
    # a new user has time to install an authenticator app and scan the code.
    auth_session_validity = 15

    explicit_auth_flows = [
      "ALLOW_USER_SRP_AUTH", # used by amazon-cognito-identity-js in the browser
      "ALLOW_REFRESH_TOKEN_AUTH",
    ]

    # Signing in, resetting a password, and confirming a code answer an unknown email the way
    # they answer a wrong password or code, so they do not tell anyone which emails have an
    # account.
    prevent_user_existence_errors = "ENABLED"

    # The client signs a person out after 10 minutes without input. It renews their tokens only
    # while they are active, so a token stolen from an idle session stops working within 10
    # minutes, and signing out revokes the token that renews them. An active session lasts at
    # most a working day before the person signs in again.
    enable_token_revocation       = true
    id_token_validity_minutes     = 10
    access_token_validity_minutes = 10
    refresh_token_validity_hours  = 12
  }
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
    email_sending_account = local.cognito_email_configuration.email_sending_account
    source_arn            = local.cognito_email_configuration.source_arn
    from_email_address    = local.cognito_email_configuration.from_email_address
  }

  # Every sign-in needs a code from an authenticator app. A user without one is asked to add one
  # at their next sign-in. The API also refuses a token that does not show the code was given.
  mfa_configuration = "ON"
  software_token_mfa_configuration {
    enabled = true
  }

  password_policy {
    minimum_length                   = local.cognito_password_policy.minimum_length
    require_lowercase                = local.cognito_password_policy.require_lowercase
    require_uppercase                = local.cognito_password_policy.require_uppercase
    require_numbers                  = local.cognito_password_policy.require_numbers
    require_symbols                  = local.cognito_password_policy.require_symbols
    temporary_password_validity_days = local.cognito_password_policy.temporary_password_validity_days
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

  auth_session_validity         = local.cognito_app_client_settings.auth_session_validity
  explicit_auth_flows           = local.cognito_app_client_settings.explicit_auth_flows
  prevent_user_existence_errors = local.cognito_app_client_settings.prevent_user_existence_errors

  enable_token_revocation = local.cognito_app_client_settings.enable_token_revocation
  id_token_validity       = local.cognito_app_client_settings.id_token_validity_minutes
  access_token_validity   = local.cognito_app_client_settings.access_token_validity_minutes
  refresh_token_validity  = local.cognito_app_client_settings.refresh_token_validity_hours
  token_validity_units {
    id_token      = "minutes"
    access_token  = "minutes"
    refresh_token = "hours"
  }
}

# PAs create their own accounts, where the environment allows it, and confirm their email with a
# code before they can sign in.
resource "aws_cognito_user_pool" "pa" {
  name = "${var.environment_name}-licensing-pa"

  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  # A PA signs in with their email however they capitalise it. The API stores it in lowercase and
  # looks the PA up in this pool with that, so a case-sensitive pool would not find them.
  # Changing this setting replaces the pool.
  username_configuration {
    case_sensitive = false
  }

  # When `pa_self_signup_enabled` is false, Cognito refuses a sign-up, and only an administrator
  # can create a PA's account.
  admin_create_user_config {
    allow_admin_create_user_only = !var.pa_self_signup_enabled
  }

  verification_message_template {
    default_email_option = "CONFIRM_WITH_CODE"
    email_subject        = "Your PA Compact confirmation code"
    email_message        = "Your PA Compact confirmation code is {####}. It works for 24 hours."
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }

  email_configuration {
    email_sending_account = local.cognito_email_configuration.email_sending_account
    source_arn            = local.cognito_email_configuration.source_arn
    from_email_address    = local.cognito_email_configuration.from_email_address
  }

  mfa_configuration = "ON"
  software_token_mfa_configuration {
    enabled = true
  }

  password_policy {
    minimum_length                   = local.cognito_password_policy.minimum_length
    require_lowercase                = local.cognito_password_policy.require_lowercase
    require_uppercase                = local.cognito_password_policy.require_uppercase
    require_numbers                  = local.cognito_password_policy.require_numbers
    require_symbols                  = local.cognito_password_policy.require_symbols
    temporary_password_validity_days = local.cognito_password_policy.temporary_password_validity_days
  }
}

# The PA pool's client has the staff client's sign-in rules and token lifetimes. PAs never use
# Cognito's own sign-in pages, so it has no redirect settings.
resource "aws_cognito_user_pool_client" "pa_web" {
  name         = "${var.environment_name}-licensing-pa-web"
  user_pool_id = aws_cognito_user_pool.pa.id

  generate_secret = false

  auth_session_validity         = local.cognito_app_client_settings.auth_session_validity
  explicit_auth_flows           = local.cognito_app_client_settings.explicit_auth_flows
  prevent_user_existence_errors = local.cognito_app_client_settings.prevent_user_existence_errors

  enable_token_revocation = local.cognito_app_client_settings.enable_token_revocation
  id_token_validity       = local.cognito_app_client_settings.id_token_validity_minutes
  access_token_validity   = local.cognito_app_client_settings.access_token_validity_minutes
  refresh_token_validity  = local.cognito_app_client_settings.refresh_token_validity_hours
  token_validity_units {
    id_token      = "minutes"
    access_token  = "minutes"
    refresh_token = "hours"
  }
}

# The Worker creates staff in the staff pool and removes a user's authenticator, in either pool,
# when it is reset. It never creates a PA. In the PA pool, the Worker also looks up who has an
# address before it emails a code to change a PA's email, and the API changes the PA's email
# when they confirm it, deleting an account that signed up with the address and never confirmed
# it. The API, the Worker, and the jobs share this task role.
resource "aws_iam_role_policy" "ecs_task_cognito" {
  name = "${var.environment_name}-${local.application_name}-cognito-policy"
  role = aws_iam_role.ecs_task_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "cognito-idp:AdminCreateUser",
          "cognito-idp:AdminGetUser",
          "cognito-idp:AdminDeleteSoftwareToken",
        ]
        Resource = aws_cognito_user_pool.main.arn
      },
      {
        Effect = "Allow"
        Action = [
          "cognito-idp:AdminGetUser",
          "cognito-idp:AdminDeleteUser",
          "cognito-idp:AdminUpdateUserAttributes",
          "cognito-idp:AdminDeleteSoftwareToken",
        ]
        Resource = aws_cognito_user_pool.pa.arn
      },
    ]
  })
}

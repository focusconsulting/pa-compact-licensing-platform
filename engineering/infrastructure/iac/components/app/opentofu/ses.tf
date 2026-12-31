# Email. The Worker sends it through SES's SMTP interface, from
# no-reply@<environment's hosted zone>. The DNS records below (DKIM, SPF, and DMARC)
# let a receiving mail server confirm that the mail really came from this domain.
#
# In a new AWS account, SES sends only to email addresses the account has verified.
# To send to anyone, request "production access" for SES in the AWS console. OpenTofu
# cannot make that request.

locals {
  email_domain     = local.hosted_zone_name
  mail_from_domain = "mail.${local.email_domain}"
}

resource "aws_sesv2_email_identity" "domain" {
  email_identity = local.email_domain

  dkim_signing_attributes {
    next_signing_key_length = "RSA_2048_BIT"
  }
}

resource "aws_route53_record" "ses_dkim" {
  count   = 3 # Easy DKIM always issues three tokens.
  zone_id = data.aws_route53_zone.main.zone_id
  name    = "${aws_sesv2_email_identity.domain.dkim_signing_attributes[0].tokens[count.index]}._domainkey.${local.email_domain}"
  type    = "CNAME"
  ttl     = 600
  records = ["${aws_sesv2_email_identity.domain.dkim_signing_attributes[0].tokens[count.index]}.dkim.amazonses.com"]
}

# Lets the two user pools in cognito.tf, and no other pool, send their invitations and codes from the domain.
resource "aws_sesv2_email_identity_policy" "cognito" {
  email_identity = aws_sesv2_email_identity.domain.email_identity
  policy_name    = "cognito-user-pool"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "cognito-idp.amazonaws.com" }
      Action    = ["ses:SendEmail", "ses:SendRawEmail"]
      Resource  = aws_sesv2_email_identity.domain.arn
      Condition = {
        StringEquals = {
          "aws:SourceAccount" = data.aws_caller_identity.current.account_id
          "aws:SourceArn"     = [aws_cognito_user_pool.main.arn, aws_cognito_user_pool.pa.arn]
        }
      }
    }]
  })
}

# Bounces go to mail.<domain>, so SPF aligns with the From domain for DMARC.
resource "aws_sesv2_email_identity_mail_from_attributes" "domain" {
  email_identity         = aws_sesv2_email_identity.domain.email_identity
  mail_from_domain       = local.mail_from_domain
  behavior_on_mx_failure = "REJECT_MESSAGE"
}

resource "aws_route53_record" "ses_mail_from_mx" {
  zone_id = data.aws_route53_zone.main.zone_id
  name    = local.mail_from_domain
  type    = "MX"
  ttl     = 600
  records = ["10 feedback-smtp.${var.aws_region}.amazonses.com"]
}

resource "aws_route53_record" "ses_mail_from_spf" {
  zone_id = data.aws_route53_zone.main.zone_id
  name    = local.mail_from_domain
  type    = "TXT"
  ttl     = 600
  records = ["v=spf1 include:amazonses.com -all"]
}

# Quarantine anything claiming the domain that fails both DKIM and SPF alignment.
resource "aws_route53_record" "dmarc" {
  zone_id = data.aws_route53_zone.main.zone_id
  name    = "_dmarc.${local.email_domain}"
  type    = "TXT"
  ttl     = 600
  records = ["v=DMARC1; p=quarantine; adkim=s; aspf=s"]
}

# SMTP needs an access key, which a task role cannot provide. The user may send only from
# the domain's no-reply address. To rotate the key: increase secret_string_wo_version on
# aws_secretsmanager_secret_version.ses_smtp below, run
# `tofu apply -replace=aws_iam_access_key.ses_smtp`, then force a new Worker deployment.
# Without the version increase the secret keeps the old key, and the Worker cannot send.
resource "aws_iam_user" "ses_smtp" {
  name = "${var.environment_name}-${local.application_name}-ses-smtp"
}

resource "aws_iam_user_policy" "ses_smtp_send" {
  name = "${var.environment_name}-${local.application_name}-ses-send"
  user = aws_iam_user.ses_smtp.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "ses:SendRawEmail"
      Resource  = aws_sesv2_email_identity.domain.arn
      Condition = { StringEquals = { "ses:FromAddress" = "no-reply@${local.email_domain}" } }
    }]
  })
}

resource "aws_iam_access_key" "ses_smtp" {
  user = aws_iam_user.ses_smtp.name
}

resource "aws_secretsmanager_secret" "ses_smtp" {
  name       = "${var.environment_name}-ses-smtp"
  kms_key_id = aws_kms_key.data.arn
}

# The SMTP password is derived from the access key's secret for this region.
# Write-only (see secrets.tf): bump secret_string_wo_version when the key is replaced.
resource "aws_secretsmanager_secret_version" "ses_smtp" {
  secret_id                = aws_secretsmanager_secret.ses_smtp.id
  secret_string_wo_version = 1
  secret_string_wo = jsonencode({
    username = aws_iam_access_key.ses_smtp.id
    password = aws_iam_access_key.ses_smtp.ses_smtp_password_v4
  })
}

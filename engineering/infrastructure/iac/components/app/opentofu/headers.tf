# The security headers CloudFront adds to every response. There are two sets, one for
# the client's pages and one for the API. They are the same except that API responses
# also get a Cache-Control header telling browsers not to store them.

locals {
  # Upload and download links use the bucket's regional host name, except in us-east-1,
  # where the AWS SDK the API uses (boto3) signs links for the global host name.
  documents_origins = [
    "https://${local.documents_bucket_name}.s3.amazonaws.com",
    "https://${local.documents_bucket_name}.s3.${var.aws_region}.amazonaws.com",
  ]

  # The browser signs in against Cognito and posts uploads straight to the documents bucket.
  content_security_policy_origins = {
    "connect-src" = concat(["https://cognito-idp.${var.aws_region}.amazonaws.com"], local.documents_origins)
    "form-action" = local.documents_origins
  }

  # The sources every environment shares are in a file, so that the end-to-end tests serve
  # the client under them too (engineering/e2e/serve-client.mts). In it:
  # - script-src 'unsafe-inline': Next's static export writes inline scripts into every
  #   page, and with no server there is nothing to issue a nonce.
  # - img-src data: USWDS's stylesheet embeds some icons as data: URLs.
  content_security_policy = join("; ", [
    for directive, sources in jsondecode(file("${path.module}/content-security-policy.json")) :
    join(" ", concat([directive], sources, lookup(local.content_security_policy_origins, directive, [])))
  ])
}

moved {
  from = aws_cloudfront_response_headers_policy.security
  to   = aws_cloudfront_response_headers_policy.security["client"]
}

resource "aws_cloudfront_response_headers_policy" "security" {
  for_each = {
    client = "security-headers"
    api    = "api-security-headers"
  }

  name = "${var.environment_name}-${local.application_name}-${each.value}"

  security_headers_config {
    strict_transport_security {
      access_control_max_age_sec = 63072000 # two years
      include_subdomains         = true
      override                   = true
    }

    content_type_options {
      override = true
    }

    frame_options {
      frame_option = "DENY"
      override     = true
    }

    referrer_policy {
      referrer_policy = "strict-origin-when-cross-origin"
      override        = true
    }

    content_security_policy {
      content_security_policy = local.content_security_policy
      override                = true
    }
  }

  custom_headers_config {
    items {
      header   = "Permissions-Policy"
      value    = "camera=(), microphone=(), geolocation=(), payment=()"
      override = true
    }

    items {
      header   = "Cross-Origin-Opener-Policy"
      value    = "same-origin"
      override = true
    }

    items {
      header   = "Cross-Origin-Resource-Policy"
      value    = "same-origin"
      override = true
    }

    # Caching is off at CloudFront already; this keeps browsers and proxies from
    # storing API responses, which carry personal data.
    dynamic "items" {
      for_each = each.key == "api" ? ["no-store"] : []

      content {
        header   = "Cache-Control"
        value    = items.value
        override = true
      }
    }
  }

  # Remove the Server header, in which S3 and the load balancer identify themselves.
  remove_headers_config {
    items {
      header = "Server"
    }
  }
}

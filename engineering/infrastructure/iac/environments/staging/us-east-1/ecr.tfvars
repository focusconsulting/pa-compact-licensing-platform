aws_region       = "us-east-1"
environment_name = "staging"
repositories = [
  {
    name                 = "pacompact-app-staging"
    image_tag_mutability = "IMMUTABLE"
    scan_on_push         = true
  }
]

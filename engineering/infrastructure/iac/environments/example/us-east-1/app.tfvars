# Identity
environment_name = "staging"
aws_region       = "us-east-1"
dns_name         = "site.staging.example.org"

# Network: an existing VPC and its private subnets, which reach the internet through a NAT
vpc_id             = "vpc-0123456789abcdef0"
private_subnet_ids = ["subnet-0123456789abcdef0", "subnet-0fedcba9876543210"]

# A certificate covering dns_name, in this environment's region, for the load balancer
acm_certificate_arn = "arn:aws:acm:us-east-1:123456789012:certificate/00000000-0000-0000-0000-000000000000"

# False only where another trail in the account already records management events
cloudtrail_management_events = true

# Not for the public: the username and password are in the staging-site-access secret
site_password_protected = true

# True only where PAs may create their own accounts
pa_self_signup_enabled = false

# False only for an environment that is torn down and whose data need not survive
deletion_protection = true

# Database
db_username             = "licensing"
db_instance_class       = "db.t4g.medium"
backup_retention_period = 7

# FSMB's Physician Data Center: its demo server here, and https://services-pdc.fsmb.org in prod
fsmb_api_url = "https://services-pdc-demo.fsmb.org"

# Compute: the ecr component's repository_url output for this environment; `just deploy` passes image_tag
repo_name = "123456789012.dkr.ecr.us-east-1.amazonaws.com/pacompact-app-staging"

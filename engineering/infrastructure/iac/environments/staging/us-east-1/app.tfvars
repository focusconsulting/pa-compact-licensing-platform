# Identity
environment_name = "staging"
aws_region       = "us-east-1"
dns_name         = "site.dev-pacompact.aws.focusconsulting.io"

# Network: outputs of the account bootstrap repo's network state (see ../README.md)
vpc_id                    = "vpc-0a520760a300eb3eb"
private_subnet_ids        = ["subnet-01b119cc89b57eca2", "subnet-0a5c78c6610614239", "subnet-01f83f12d69e137fe"]
jumpbox_security_group_id = "sg-047f2c20cd2e3b2ee"

# The wildcard certificate for the zone, in this environment's region, for the load balancer
acm_certificate_arn = "arn:aws:acm:us-east-1:126942145463:certificate/9445a6cd-f7f8-46eb-9a13-eeccc6d57a4b"

# The account's baseline trail (focus-baseline-dev-pacompact) already records management
# writes; this environment's trail adds reads and writes of uploaded documents.
cloudtrail_management_events = false

# Not for the public: the username and password are in the staging-site-access secret
site_password_protected = true

pa_self_signup_enabled = true

# Staging is spun up and torn down by design
deletion_protection = false

# Database
db_username             = "licensing"
db_instance_class       = "db.t4g.medium"
backup_retention_period = 7

# FSMB: the demo server outside prod
fsmb_api_url = "https://services-pdc-demo.fsmb.org"

# Compute: the ecr component's repository_url output for this environment; `just deploy` passes image_tag
repo_name = "126942145463.dkr.ecr.us-east-1.amazonaws.com/pacompact-app-staging"

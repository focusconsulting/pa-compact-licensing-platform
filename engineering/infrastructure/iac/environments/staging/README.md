# Focus's staging environment

Not delivered to the client repository: these files name Focus's own AWS
account, state bucket, and domain.

The account is the one Focus created as `dev-pacompact` (126942145463), which
is why its state bucket and DNS zone carry that name. Its VPC, private
subnets, NAT (`fck-nat`), and jumpbox come from Focus's account bootstrap
repo; `vpc_id`, `private_subnet_ids`, and `jumpbox_security_group_id` in
`app.tfvars` are that repo's outputs. Its baseline trail,
`focus-baseline-dev-pacompact`, records management writes in `us-east-1` to a
central Focus bucket, so `cloudtrail_management_events` is off here.

## Getting access

The account is reached through Focus's IAM Identity Center with the
`AccountDeveloperAccess` role. Ask the team for the start URL, then add to
`~/.aws/config`:

```ini
[sso-session focus]
sso_start_url = <the start URL>
sso_region = us-east-1

[profile staging-pacompact]
sso_session = focus
sso_account_id = 126942145463
sso_role_name = AccountDeveloperAccess
region = us-east-1
```

Sign in once a day and point the commands at the profile:

```bash
aws sso login --profile staging-pacompact
aws sts get-caller-identity --profile staging-pacompact   # Account must be 126942145463
export AWS_PROFILE=staging-pacompact
just plan app staging
```

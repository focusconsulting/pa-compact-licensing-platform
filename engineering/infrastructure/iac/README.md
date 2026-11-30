# PA Compact infrastructure

The AWS infrastructure, as OpenTofu code ([ADR-0015](../../adrs/0015-opentofu-for-infrastructure.md)).
What it builds is drawn in [`engineering/docs/architecture.md`](../../docs/architecture.md).

## Layout

```text
components/<component>/opentofu/   The code: app (everything the system runs on) and ecr (the image repositories)
environments/<env>/<region>/        One backend and one tfvars file per component, per environment
```

Each environment is an `<env>/<region>` directory holding
`<component>.backend.hcl` (the S3 bucket and key its state is kept in) and
`<component>.tfvars` (its values). The code is the same for every
environment; only those files differ, and the module refuses an
`environment_name` other than `staging` or `prod`.
[`environments/example/`](environments/example/us-east-1/) is a complete set
with placeholder values.

## Prerequisites

- OpenTofu and `just`, at the versions in the root [`.tool-versions`](../../../.tool-versions)
  (`asdf install` from the repository root).
- The AWS CLI (`asdf plugin add awscli`), with credentials for the
  environment's AWS account in the shell (`AWS_PROFILE`, for one). `just check`
  needs none.

## Commands

From `engineering/infrastructure/`:

```bash
just check             # tofu fmt -check and tofu validate on every component; what CI runs
just fmt               # format every .tf file
just plan app staging  # plan a component against an environment
just apply app staging # apply it (asks for confirmation)
```

`plan` and `apply` initialise the component against the environment's backend
first, so switching environments on one checkout needs nothing else. Apply
`ecr` before `app` in a new environment: `app` needs the repository `ecr`
creates.

Every pull request that touches this directory runs `just check` in
[`.github/workflows/iac.yml`](../../../.github/workflows/iac.yml), then plans
each component against `staging` and posts the plan as a comment on the pull
request. The `app` plan runs the image the pull request's commit would
build, so it always shows the task definitions changing.

## Deploying

A deploy is `just deploy <env>`: apply `ecr`, build and push the API image
tagged with the commit, apply `app` with that tag, build the client from the
app outputs, sync it to S3, and invalidate CloudFront. The client is a static
export, one `.html` file per page, so CloudFront rewrites a page's address to
its file (`page_html` in `cdn.tf`). Nothing else deploys
anything, and nothing deploys on its own: staging is deployed when someone runs
the `Deploy` workflow, until the team turns on deploy-on-merge.

| Trigger | Environment | Gate |
|---|---|---|
| Running the `Deploy` workflow by hand (Actions, Run workflow) | `staging` | Whoever can run workflows; a merge to `main` does not deploy yet |
| Tag `v*-rc*` | `staging` | The `staging` GitHub Environment's protection rules |
| Tag `v*` (no `-rc`) | `prod` | The `prod` GitHub Environment's required reviewers |

[`deploy.yml`](../../../.github/workflows/deploy.yml) runs it from the
environment's GitHub Environment, whose variables name the role to assume
(`AWS_APPLY_ROLE_ARN`) and the region. Deploys to one environment run one at
a time. From a laptop, with the environment's credentials, `just deploy staging`
does the same thing. Until `prod` has environment files, a tag
stops at the Environment's review and, if approved, fails at `just init`.

## Pausing an environment

A paused environment keeps its database, users, documents, and address, and
runs nothing billed by the hour: no Aurora instance, no API or Worker tasks,
and no scheduled jobs. Staging paused costs the load balancer and storage,
about $20 a month against about $150 running.

Run the `Pause or resume` workflow (Actions, Run workflow), or from a laptop:

```bash
just pause staging    # stops it within a few minutes
just resume staging   # back on the same image and data in about ten minutes
```

Both write the SSM parameter `/<env>/licensing/paused` and apply `app` with the
image already running. The module reads the parameter on every apply and never
sets it, so a deploy to a paused environment updates it and leaves it paused.
They need the `image_tag` and `repo_name` outputs, so an environment last
deployed before they existed needs one deploy first.

While paused, the site loads but its API calls fail, and the two alarms that
watch for a stopped Worker or scheduler send nothing.

## What differs between environments

Everything an environment chooses is a variable set in its tfvars files;
the module has no environment-specific defaults. Each is described in
[`app`'s](components/app/opentofu/variables.tf) and
[`ecr`'s](components/ecr/opentofu/variables.tf) `variables.tf`.

## Adding an environment

1. Copy [`environments/example/us-east-1/`](environments/example/us-east-1/)
   to `environments/<env>/<region>/` and replace its placeholder values. Each
   backend's `key` carries the environment name.
2. Make what the module looks up, which it does not create:
   - The state bucket, with versioning.
   - A VPC with private subnets in at least two availability zones
     (`vpc_id`, `private_subnet_ids`) that reach the internet through a NAT.
     The tasks can't start without it: they fetch secrets and images and
     verify Cognito tokens over the internet. **Production must use the AWS
     managed NAT Gateway**, not a NAT instance.
   - A public Route 53 hosted zone for the parent of `dns_name`, and an issued
     wildcard ACM certificate for it in `us-east-1`, which CloudFront uses and
     the module looks up.
   - A certificate covering `dns_name` in the environment's own region, for the
     load balancer; its ARN is `acm_certificate_arn`. In `us-east-1` it is the
     same wildcard certificate. Anywhere else it is a second one, since a load
     balancer can use only a certificate from its own region.
   - The Secrets Manager secret `<env>-slack-tfvar` (keys `slack_team_id`,
     `slack_channel_id`).
   - A jumpbox, if wanted; its security group is `jumpbox_security_group_id`.
   - SES production access for the account; a new account's SES sends only to
     verified addresses.
3. `just apply ecr <env>`, put its `repository_url` in `app.tfvars` as
   `repo_name`, then `just apply app <env>`.

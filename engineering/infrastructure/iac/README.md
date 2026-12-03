# PA Compact infrastructure

The AWS infrastructure, as OpenTofu code.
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

- [OpenTofu](https://opentofu.org/docs/intro/install/) and
  [`just`](https://just.systems/man/en/packages.html), at the versions in the
  root [`.tool-versions`](../../../.tool-versions). With
  [asdf](https://asdf-vm.com/guide/getting-started.html), `asdf install` from
  the repository root installs both.
- The [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html),
  with credentials for the environment's AWS account in the shell (for
  example, `AWS_PROFILE`). `just check` needs no credentials.
- To deploy, also Docker, `jq`, Node, and `pnpm`: a deploy builds the API image
  and the client.

## Commands

From `engineering/infrastructure/`:

```bash
just check             # tofu fmt -check and tofu validate on every component; what CI runs
just fmt               # format every .tf file
just plan ecr staging  # plan a component against an environment
just apply ecr staging # apply it (asks for confirmation)
just plan app staging -var image_tag=$(git rev-parse HEAD)
```

`ecr` comes before `app` in a new environment, because `app` needs the image
repository that `ecr` creates. `app` also needs to be told which image to run
(`image_tag`, a commit SHA), so it is applied by `just deploy`, below, which
builds that image first. `plan` and `apply` connect to the environment's state
first, so one checkout can switch between environments with no other step.

Every pull request that changes this directory runs `just check` in
[`.github/workflows/iac.yml`](../../../.github/workflows/iac.yml), then plans
each component against `staging` and posts the plan as a comment on the pull
request. The `app` plan uses the pull request's commit as the image tag, so it
always lists the three task definitions as changing, even when the pull request
changes no infrastructure.

## Deploying

A deploy is `just deploy <env>`, which:

1. applies `ecr`
2. builds the API image and pushes it, tagged with the commit
3. applies `app` with that tag
4. builds the client from the `app` outputs
5. syncs the client to S3
6. invalidates CloudFront

A deploy starts only when a person starts it.

Production is deployed only by pushing a `v*` tag (without `-rc`), after the
`prod` GitHub Environment's required reviewers approve. No one runs
`just deploy prod` from their own machine. There are no `prod` environment
files yet, so a production tag fails until they are added (see below).

Staging is deployed in one of three ways:

- Someone runs the `Deploy` workflow by hand (Actions, Run workflow).
- Someone pushes a `v*-rc*` tag.
- Someone with staging's AWS credentials runs `just deploy staging` on their
  own machine.

Staging is not kept running all the time. A deploy does not start a paused
environment: it stays paused until someone runs `just resume staging` (see
below).

The workflow and the tags run [`deploy.yml`](../../../.github/workflows/deploy.yml).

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

While paused, the site loads but its API calls fail, and the two alarms that
watch for a stopped Worker or scheduler send nothing.

## What differs between environments

Everything an environment chooses is a variable set in its tfvars files;
the module has no environment-specific defaults. Each is described in
[`app`'s](components/app/opentofu/variables.tf) and
[`ecr`'s](components/ecr/opentofu/variables.tf) `variables.tf`.

## Setting up a new environment

`<env>` is `staging` or `prod`.

1. Copy [`environments/example/us-east-1/`](environments/example/us-east-1/)
   to `environments/<env>/<region>/` and replace its placeholder values. Each
   backend's `key` carries the environment name.
2. Create what the code expects to find. It creates none of these itself:
   - An S3 bucket for the OpenTofu state, with versioning on. Its name is the
     `bucket` in both `.backend.hcl` files.
   - A VPC with private subnets in at least two availability zones
     (`vpc_id`, `private_subnet_ids`). The subnets must reach the internet
     through a NAT, because the tasks download their image and secrets and
     check sign-in tokens over the internet. **Production must use the AWS
     managed NAT Gateway**, not a NAT instance.
   - A public Route 53 hosted zone for the parent of `dns_name`. For
     `site.staging.example.org`, that is `staging.example.org`.
   - An issued wildcard ACM certificate for that zone in `us-east-1`.
     CloudFront uses it, and the code looks it up by the zone's name.
   - A certificate that covers `dns_name` in the environment's own region, for
     the load balancer. Its ARN is `acm_certificate_arn`. In `us-east-1` this
     is the same wildcard certificate.
   - A Secrets Manager secret named `<env>-slack-tfvar`, holding JSON with the
     keys `slack_team_id` and `slack_channel_id`. It is required: alarms are
     sent to that Slack channel through AWS Chatbot, and the Slack workspace
     must first be authorised in the AWS Chatbot console.
   - Production access for SES. Until it is granted, a new account can send
     email only to addresses it has verified.
   - Optionally, a jumpbox for reaching the database. Its security group is
     `jumpbox_security_group_id`.
3. Create the image repository. The command prints `ecr_repositories`; put
   its `repository_url` in `app.tfvars` as `repo_name`, which `just plan app`
   reads:

   ```bash
   just apply ecr <env>
   ```

4. Deploy:

   ```bash
   just deploy <env>
   ```

5. To deploy and pause from GitHub Actions, create a GitHub Environment named
   `<env>` with two variables: `AWS_APPLY_ROLE_ARN`, an IAM role the workflows
   may assume to apply changes, and `AWS_REGION`. Pull request plans read
   `AWS_PLAN_ROLE_ARN`, a read-only role, and `AWS_REGION` from the
   repository's variables.

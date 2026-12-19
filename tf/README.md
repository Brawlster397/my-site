# tf/ - Terraform for brawleyantone.net

Three separate Terraform roots, each with its own local state:

| Folder | Manages | Region |
| --- | --- | --- |
| `tf/` | Route 53 hosted zone, ACM certificate (+ DNS validation), the `A`/`AAAA` records, and the CloudFront distribution (`generated.tf`) | `us-east-2`, certificate in `us-east-1` |
| `tf/github-oidc/` | GitHub OIDC provider and `github-deploy-role`, which both deploy workflows assume | `us-east-2` |
| `tf/weather/` | `weather-history` DynamoDB table, `weather-ingest` Lambda and its IAM role, log group, and the hourly EventBridge schedule | `us-east-2` |

The S3 site bucket (`brawley-site-prod`) was created by hand and isn't in
Terraform yet.

## Running Terraform

Use short-lived console credentials, not access keys:

```powershell
aws login
aws sts get-caller-identity   # account 300645427543
cd tf\weather                 # or tf, or tf\github-oidc
terraform init                # first time only, per folder
terraform plan
terraform apply
```

Always read the plan before applying. If Terraform can't find credentials,
use the `credential_process` profile described in the root
[README](../README.md#aws-credentials).

## State

State files (`terraform.tfstate`) are gitignored and live only in these
folders on the laptop. Back them up. If one is lost, the resources still exist
in AWS but have to be re-imported before Terraform can manage them again.

## Per-folder notes

### tf/weather

- Terraform creates the Lambda, but code updates come from the
  **Deploy weather Lambda** workflow (`lifecycle.ignore_changes` on the code).
  Don't expect `terraform apply` to ship handler changes.
- The Lambda's role allows `dynamodb:PutItem` and `dynamodb:Query` on its
  table, `s3:PutObject` on `weather/*` in the site bucket, and its own logs.
- The table uses provisioned 1 RCU / 1 WCU to stay in the free tier, and has
  deletion protection on.
- `terraform.tfvars` is committed and the repo is public, so pass any secret
  values with `TF_VAR_*` environment variables or a gitignored `*.auto.tfvars`.
- The healthchecks.io ping URL is one such secret. Keep it in
  `tf/weather/heartbeat.auto.tfvars`, which Terraform loads automatically:
  ```hcl
  heartbeat_url = "https://hc-ping.com/<your-check-uuid>"
  ```
  Leaving it empty turns the heartbeat off. It reaches the Lambda as the
  `HEARTBEAT_URL` environment variable.

### tf/github-oidc

- The trust policy only accepts tokens for this repo's `production`
  environment, using GitHub's immutable subject format
  (`owner@id/name@id`), so a deleted and recreated repo with the same name
  can't assume the role.
- The role ARN output goes in the repo variable `AWS_ROLE_ARN`.
- If a new workflow needs to touch another AWS resource (for example a second
  Lambda), add it to `github-deploy-policy` here and apply before merging.

### tf/ (DNS, certificate, CloudFront)

- The domain is registered at Namecheap, with its nameservers pointed at this
  Route 53 zone (`terraform output name_servers`).
- `generated.tf` was produced with `terraform plan -generate-config-out` to
  import the existing distribution, then edited to use the domain aliases and
  the Terraform-managed certificate.
- No WAF web ACL is attached (it was removed in December 2026 to cut cost).

## History: moving the domain into this account

The domain's DNS used to point at a Route 53 zone in an older, now-disabled
AWS account. It was moved by creating the zone here
(`terraform apply -target="aws_route53_zone.main"`), switching Namecheap's
nameservers to the new ones, importing the CloudFront distribution, and then
applying the certificate and records. If a `CNAMEAlreadyExists` error ever
comes up, the old account still holds the domain on a distribution, and AWS
Support can release it.

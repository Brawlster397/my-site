variable "region" {
  type    = string
  default = "us-east-2"
}

variable "github_repo" {
  description = <<-EOT
    Repo allowed to assume the role, as it appears in the OIDC sub claim.
    This repo uses immutable subjects (owner@id/name@id), so a recreated repo
    with the same name can't assume the role. Check with:
    gh api repos/Brawlster397/my-site/actions/oidc/customization/sub
  EOT
  type        = string
  default     = "Brawlster397@17056096/my-site@1490289307"
}

variable "site_bucket_name" {
  type    = string
  default = "brawley-site-prod"
}

variable "cloudfront_distribution_id" {
  type    = string
  default = "E6NHXDXDJF1WF"
}

variable "lambda_function_name" {
  type    = string
  default = "weather-ingest"
}

variable "region" {
  type    = string
  default = "us-east-2"
}

variable "github_repo" {
  description = "owner/name of the repo allowed to assume the role."
  type        = string
  default     = "Brawlster397/my-site"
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

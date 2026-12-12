variable "domain_name" {
  type    = string
  default = "brawleyantone.net"
}

variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "cloudfront_distribution_id" {
  description = "Same value as the CLOUDFRONT_DIST_ID GitHub variable"
  type        = string
}

variable "region" {
  description = "AWS region for the table, Lambda and schedule."
  type        = string
  default     = "us-east-1"
}

variable "site_bucket_name" {
  description = "Name of the existing S3 bucket behind your CloudFront site (latest.json is written to weather/ in it)."
  type        = string
}

variable "location_name" {
  description = "Partition key value for this location's readings."
  type        = string
  default     = "tucson"
}

variable "latitude" {
  type    = string
  default = "32.2226"
}

variable "longitude" {
  type    = string
  default = "-110.9747"
}

variable "schedule_expression" {
  description = "How often to pull weather. rate(1 hour) is ~720 runs/month."
  type        = string
  default     = "rate(1 hour)"
}

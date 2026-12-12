# __generated__ by Terraform
# Please review these resources and move them into your main configuration files.

# __generated__ by Terraform from "E6NHXDXDJF1WF"
resource "aws_cloudfront_distribution" "site" {
  aliases             = ["brawleyantone.net", "www.brawleyantone.net"]
  comment             = null
  default_root_object = "index.html"
  enabled             = true
  http_version        = "http2"
  is_ipv6_enabled     = true
  price_class         = "PriceClass_All"
  retain_on_delete    = false
  staging             = false
  tags = {
    Name = "site-dist-prod"
  }
  wait_for_deployment = true
  web_acl_id          = "arn:aws:wafv2:us-east-1:300645427543:global/webacl/CreatedByCloudFront-381ba0f4/3da23f34-9b06-4d57-84b2-c31ba7e0a4d2"
  default_cache_behavior {
    allowed_methods            = ["GET", "HEAD"]
    cache_policy_id            = "658327ea-f89d-4fab-a63d-7e88639e58f6"
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    default_ttl                = 0
    field_level_encryption_id  = null
    max_ttl                    = 0
    min_ttl                    = 0
    origin_request_policy_id   = null
    realtime_log_config_arn    = null
    response_headers_policy_id = null
    smooth_streaming           = false
    target_origin_id           = "brawley-site-prod.s3.us-east-2.amazonaws.com-mxgfyz3j52l"
    trusted_key_groups         = []
    trusted_signers            = []
    viewer_protocol_policy     = "redirect-to-https"
    grpc_config {
      enabled = false
    }
  }
  origin {
    connection_attempts      = 3
    connection_timeout       = 10
    domain_name              = "brawley-site-prod.s3.us-east-2.amazonaws.com"
    origin_access_control_id = "E3GPTZ2COQYZPL"
    origin_id                = "brawley-site-prod.s3.us-east-2.amazonaws.com-mxgfyz3j52l"
    origin_path              = null
  }
  restrictions {
    geo_restriction {
      locations        = []
      restriction_type = "none"
    }
  }
  viewer_certificate {
    acm_certificate_arn            = aws_acm_certificate_validation.site.certificate_arn
    cloudfront_default_certificate = false
    iam_certificate_id             = null
    minimum_protocol_version       = "TLSv1.2_2021"
    ssl_support_method             = "sni-only"
  }
}

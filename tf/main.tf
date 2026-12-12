locals {
  site_names = [var.domain_name, "www.${var.domain_name}"]
}

# ---------------------------------------------------------------------------
# Hosted zone (replaces the one stuck in the old, disabled account)
# ---------------------------------------------------------------------------
resource "aws_route53_zone" "main" {
  name    = var.domain_name
  comment = "Managed by Terraform"
}

# ---------------------------------------------------------------------------
# TLS certificate for the root domain + www (must be us-east-1 for CloudFront)
# ---------------------------------------------------------------------------
resource "aws_acm_certificate" "site" {
  provider                  = aws.us_east_1
  domain_name               = var.domain_name
  subject_alternative_names = ["www.${var.domain_name}"]
  validation_method         = "DNS"

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_route53_record" "cert_validation" {
  for_each = {
    for dvo in aws_acm_certificate.site.domain_validation_options : dvo.domain_name => {
      name   = dvo.resource_record_name
      record = dvo.resource_record_value
      type   = dvo.resource_record_type
    }
  }

  allow_overwrite = true
  zone_id         = aws_route53_zone.main.zone_id
  name            = each.value.name
  type            = each.value.type
  ttl             = 60
  records         = [each.value.record]
}

# Waits until ACM sees the validation records. This only succeeds after
# Namecheap is pointed at the new zone's nameservers.
resource "aws_acm_certificate_validation" "site" {
  provider                = aws.us_east_1
  certificate_arn         = aws_acm_certificate.site.arn
  validation_record_fqdns = [for r in aws_route53_record.cert_validation : r.fqdn]
}

# ---------------------------------------------------------------------------
# Point brawleyantone.net and www at CloudFront (A + AAAA alias records)
# ---------------------------------------------------------------------------
# Read through a data source so these records don't depend on the imported
# resource block existing yet.
data "aws_cloudfront_distribution" "site" {
  id = var.cloudfront_distribution_id
}

resource "aws_route53_record" "site" {
  for_each = {
    for pair in setproduct(local.site_names, ["A", "AAAA"]) :
    "${pair[0]}-${pair[1]}" => { name = pair[0], type = pair[1] }
  }

  zone_id = aws_route53_zone.main.zone_id
  name    = each.value.name
  type    = each.value.type

  alias {
    name                   = data.aws_cloudfront_distribution.site.domain_name
    zone_id                = data.aws_cloudfront_distribution.site.hosted_zone_id
    evaluate_target_health = false
  }
}

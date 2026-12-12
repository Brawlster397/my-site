output "name_servers" {
  description = "Paste these into Namecheap > Nameservers > Custom DNS"
  value       = aws_route53_zone.main.name_servers
}

output "certificate_arn" {
  value = aws_acm_certificate.site.arn
}

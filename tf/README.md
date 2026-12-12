# tf/ - brawleyantone.net DNS + CloudFront

Run from the VS Code terminal (PowerShell) with your own admin AWS credentials:
`$env:AWS_PROFILE = "yourprofile"` (not the GitHub deploy user).

1. Put your distribution ID in `terraform.tfvars` and `imports.tf`.
2. Create the hosted zone:
   ```powershell
   cd tf
   terraform init
   terraform apply -target="aws_route53_zone.main"
   terraform output name_servers
   ```
3. Namecheap > Domain List > Manage > Nameservers > Custom DNS:
   replace the 4 old awsdns entries with the new ones and save.
4. Generate config for the live distribution:
   ```powershell
   terraform plan -generate-config-out="cloudfront.tf"
   ```
5. Edit `cloudfront.tf`:
   - `aliases = ["brawleyantone.net", "www.brawleyantone.net"]`
   - replace the whole `viewer_certificate { ... }` block with:
     ```hcl
     viewer_certificate {
       acm_certificate_arn      = aws_acm_certificate_validation.site.certificate_arn
       ssl_support_method       = "sni-only"
       minimum_protocol_version = "TLSv1.2_2021"
     }
     ```
   - make sure `is_ipv6_enabled = true`
6. Apply:
   ```powershell
   terraform plan
   terraform apply
   ```
   Certificate validation waits for the Namecheap change to take effect.

If you get `CNAMEAlreadyExists`, the old account's distribution still holds the
domain; AWS Support can release it.

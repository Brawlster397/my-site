output "role_arn" {
  description = "Set as the AWS_ROLE_ARN GitHub variable."
  value       = aws_iam_role.github_deploy.arn
}

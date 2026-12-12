output "table_name" {
  value = aws_dynamodb_table.weather.name
}

output "function_name" {
  value = aws_lambda_function.weather_ingest.function_name
}

output "latest_json_path" {
  description = "Fetch this path from your site, e.g. https://brawleyantone.net/weather/latest.json"
  value       = "/weather/latest.json"
}

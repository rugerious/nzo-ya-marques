output "table_name" {
  value = aws_dynamodb_table.jobs.name
}

output "function_name" {
  value = aws_lambda_function.radar.function_name
}

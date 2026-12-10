output "table_name" {
  value = aws_dynamodb_table.jobs.name
}

output "table_arn" {
  value = aws_dynamodb_table.jobs.arn
}

output "function_name" {
  value = aws_lambda_function.radar.function_name
}

output "fit_function_name" {
  value = aws_lambda_function.fit.function_name
}

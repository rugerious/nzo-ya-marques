output "api_domain" {
  description = "Host name of the HTTP API, used as a CloudFront origin."
  value       = replace(aws_apigatewayv2_api.private.api_endpoint, "https://", "")
}

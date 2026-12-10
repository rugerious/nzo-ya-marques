output "user_pool_id" {
  value = aws_cognito_user_pool.private.id
}

output "client_id" {
  description = "Public by design: a browser app's client ID is not a secret."
  value       = aws_cognito_user_pool_client.site.id
}

output "login_domain" {
  value = "${aws_cognito_user_pool_domain.login.domain}.auth.${data.aws_region.current.region}.amazoncognito.com"
}

output "issuer" {
  description = "JWT issuer, for the API Gateway authorizer in task 3.3."
  value       = "https://cognito-idp.${data.aws_region.current.region}.amazonaws.com/${aws_cognito_user_pool.private.id}"
}

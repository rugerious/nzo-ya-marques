# Private area sign-in (task 3.2). Google credentials come from the gitignored terraform.tfvars.
variable "google_client_id" {
  description = "OAuth client ID from the Google Auth Platform."
  type        = string
}

variable "google_client_secret" {
  description = "OAuth client secret from the Google Auth Platform."
  type        = string
  sensitive   = true
}

module "auth" {
  source               = "./auth"
  site_url             = "https://${var.domain}"
  source_dir           = "${path.root}/../auth/src"
  google_client_id     = var.google_client_id
  google_client_secret = var.google_client_secret
}

output "auth_login_domain" {
  value = module.auth.login_domain
}

output "auth_client_id" {
  value = module.auth.client_id
}

output "auth_user_pool_id" {
  value = module.auth.user_pool_id
}

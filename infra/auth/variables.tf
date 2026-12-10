variable "name_prefix" {
  description = "Prefix for every resource name."
  type        = string
  default     = "nzoyamarques"
}

variable "domain_prefix" {
  description = "Cognito login domain: <prefix>.auth.<region>.amazoncognito.com"
  type        = string
  default     = "nzoyamarques"
}

variable "site_url" {
  description = "Public site address; the private page lives under it."
  type        = string
}

variable "source_dir" {
  description = "Folder with the pre sign-up trigger code."
  type        = string
}

variable "google_client_id" {
  description = "OAuth client ID from the Google Auth Platform."
  type        = string
}

variable "google_client_secret" {
  description = "OAuth client secret from the Google Auth Platform (tfvars only, never Git)."
  type        = string
  sensitive   = true
}

variable "allowlist_param" {
  description = "SSM String with the invited emails, comma-separated (created by hand)."
  type        = string
  default     = "/nzo/private/allowed-emails"
}

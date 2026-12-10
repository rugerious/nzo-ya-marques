variable "name_prefix" {
  description = "Prefix for every resource name."
  type        = string
  default     = "nzoyamarques"
}

variable "source_dir" {
  description = "Folder with the API Lambda code."
  type        = string
}

variable "issuer" {
  description = "Cognito user pool issuer URL (JWT iss)."
  type        = string
}

variable "audience" {
  description = "Cognito app client ID the ID token must be issued for (JWT aud)."
  type        = string
}

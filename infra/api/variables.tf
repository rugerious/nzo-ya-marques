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

variable "jobs_table_name" {
  description = "DynamoDB table the job radar writes to."
  type        = string
}

variable "jobs_table_arn" {
  description = "ARN of the job radar table (read, and the applied flag)."
  type        = string
}

variable "name_prefix" {
  description = "Prefix for every resource name."
  type        = string
  default     = "nzo"
}

variable "source_dir" {
  description = "Folder with the Lambda Python code (handler.py, reed.py, sieve.py)."
  type        = string
}

variable "reed_key_param" {
  description = "SSM SecureString holding the Reed API key (created by hand)."
  type        = string
  default     = "/nzo/job-radar/reed-api-key"
}

variable "searches_param" {
  description = "SSM String holding the private JSON search list (created by hand)."
  type        = string
  default     = "/nzo/job-radar/searches"
}

variable "schedule" {
  description = "How often the radar runs."
  type        = string
  default     = "rate(3 hours)"
}

variable "adzuna_keys_param" {
  description = "SSM SecureString with {\"app_id\", \"app_key\"} for Adzuna (created by hand; optional, Reed runs alone without it)."
  type        = string
  default     = "/nzo/job-radar/adzuna-keys"
}

variable "profile_param" {
  description = "SSM String with the candidate profile used to score fit (created by hand, private)."
  type        = string
  default     = "/nzo/job-radar/profile"
}

variable "fit_model_id" {
  description = "Bedrock model that scores fit. Nova Lite: cheap, and already proven in this account."
  type        = string
  default     = "amazon.nova-lite-v1:0"
}

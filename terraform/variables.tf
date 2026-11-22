variable "aws_region" {
  description = "Region for every resource. ap-south-1 = Mumbai."
  type        = string
  default     = "ap-south-1"
}

variable "project" {
  description = "Short project slug used in resource names."
  type        = string
  default     = "ticketdesk"
}

variable "environment" {
  description = "Deployment environment (dev, staging, prod)."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be dev, staging or prod."
  }
}

variable "owner" {
  description = "Owner tag value, e.g. your name or student id."
  type        = string
  default     = "student"
}

variable "cost_center" {
  description = "Cost allocation tag."
  type        = string
  default     = "coursework"
}

variable "admin_cidr" {
  description = "CIDR allowed to reach the web UI (and SSH if enabled). Defaults to the caller's current public IP /32."
  type        = string
  default     = null

  validation {
    condition     = var.admin_cidr == null || can(cidrnetmask(var.admin_cidr))
    error_message = "admin_cidr must be a valid CIDR block, e.g. 203.0.113.10/32."
  }
}

variable "enable_ssh" {
  description = "Open port 22 from admin_cidr. Prefer SSM Session Manager (enabled by default) over SSH."
  type        = bool
  default     = false
}

variable "key_name" {
  description = "Existing EC2 key pair for SSH. Only used when enable_ssh is true."
  type        = string
  default     = ""
}

variable "instance_type" {
  description = "EC2 size for the application server."
  type        = string
  default     = "t3.micro"
}

variable "db_instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.t4g.micro"
}

variable "db_name" {
  description = "Initial database name."
  type        = string
  default     = "ticketdesk"
}

variable "db_username" {
  description = "RDS master username. The password is generated and stored in SSM."
  type        = string
  default     = "ticketdesk_app"
}

variable "db_engine_version" {
  description = "PostgreSQL major version. AWS selects the latest minor release."
  type        = string
  default     = "16"
}

variable "db_allocated_storage" {
  description = "Initial RDS storage in GB (gp3)."
  type        = number
  default     = 20
}

variable "db_backup_retention_days" {
  description = "Automated backup retention. 7 is the course-project default."
  type        = number
  default     = 7
}

variable "deletion_protection" {
  description = "Keep RDS deletion protection on. Disable deliberately before a destroy."
  type        = bool
  default     = true
}

variable "session_https_only" {
  description = "Mark the session cookie Secure. Enable once the app is behind TLS."
  type        = bool
  default     = false
}

variable "alarm_email" {
  description = "Optional email for CloudWatch alarm notifications. Leave empty to skip the subscription."
  type        = string
  default     = ""
}

variable "extra_allowed_origins" {
  description = "Extra browser origins allowed to PUT attachments to S3 (the instance public URL is added automatically)."
  type        = list(string)
  default     = []
}

variable "max_upload_bytes" {
  description = "Maximum attachment size enforced by the app and the Lambda."
  type        = number
  default     = 5242880
}

variable "allowed_extensions" {
  description = "Attachment extensions accepted by the app and the Lambda."
  type        = list(string)
  default     = [".pdf", ".png", ".jpg", ".jpeg", ".txt", ".csv", ".log"]
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention."
  type        = number
  default     = 14
}

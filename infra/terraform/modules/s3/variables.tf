variable "project_name" {
  description = "Project name used for S3 resource tagging."
  type        = string

  validation {
    condition     = length(trimspace(var.project_name)) > 0
    error_message = "Project name cannot be empty."
  }
}

variable "bucket_name" {
  description = "Globally unique S3 bucket name."
  type        = string

  validation {
    condition = (
      length(var.bucket_name) >= 3 &&
      length(var.bucket_name) <= 63 &&
      can(regex("^[a-z0-9][a-z0-9.-]*[a-z0-9]$", var.bucket_name)) &&
      !can(regex("\\.\\.", var.bucket_name)) &&
      !can(regex("\\.(-|$)|(-)\\.", var.bucket_name))
    )

    error_message = "Bucket name must be 3-63 characters, use lowercase letters, numbers, periods or hyphens, and must not contain adjacent periods or period-hyphen combinations."
  }
}

variable "tags" {
  description = "Common resource tags."
  type        = map(string)
  default     = {}
}
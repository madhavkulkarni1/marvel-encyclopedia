
variable "project_name" {
  description = "Project name used as the ECR repository prefix."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9]+([._-][a-z0-9]+)*$", var.project_name))
    error_message = "Project name must contain lowercase letters, numbers, periods, underscores, or hyphens."
  }
}

variable "repository_names" {
  description = "Names of ECR repositories to create."
  type        = list(string)
  default     = ["api", "ingestor"]

  validation {
    condition     = length(var.repository_names) > 0
    error_message = "At least one ECR repository name is required."
  }

  validation {
    condition     = length(distinct(var.repository_names)) == length(var.repository_names)
    error_message = "ECR repository names must be unique."
  }

  validation {
    condition = alltrue([
      for name in var.repository_names :
      can(regex("^[a-z0-9]+([._-][a-z0-9]+)*$", name))
    ])
    error_message = "Each ECR repository name must contain lowercase letters, numbers, periods, underscores, or hyphens, without consecutive separators."
  }
}

variable "tags" {
  description = "Common resource tags."
  type        = map(string)
  default     = {}
}

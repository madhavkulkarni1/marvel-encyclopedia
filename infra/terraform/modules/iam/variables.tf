variable "project_name" {
  description = "Project name used for IAM resource naming."
  type        = string
}

variable "github_repository" {
  description = "GitHub repository in owner/repository format."
  type        = string

  default = "madhavkulkarni1/marvel-encyclopedia"

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", var.github_repository))
    error_message = "Provide the GitHub repository in owner/repository format."
  }
}

variable "github_branch" {
  description = "Git branch permitted to assume the GitHub Actions role."
  type        = string
  default     = "main"
}

variable "ecr_repository_arns" {
  description = "ARNs of ECR repositories GitHub Actions can push to."
  type        = list(string)

  validation {
    condition     = length(var.ecr_repository_arns) > 0
    error_message = "At least one ECR repository ARN is required."
  }
}

variable "eks_cluster_arn" {
  description = "ARN of the EKS cluster GitHub Actions can describe."
  type        = string
}

variable "tags" {
  description = "Common resource tags."
  type        = map(string)
  default     = {}
}
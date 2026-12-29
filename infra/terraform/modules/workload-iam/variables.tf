variable "name" {
  description = "Name prefix for the EKS workload IAM role."
  type        = string
}

variable "bucket_arn" {
  description = "ARN of the S3 bucket accessible to workloads."
  type        = string
}

variable "cluster_arn" {
  description = "ARN of the EKS cluster allowed to assume this role."
  type        = string
}

variable "tags" {
  description = "Tags applied to IAM resources."
  type        = map(string)
  default     = {}
}
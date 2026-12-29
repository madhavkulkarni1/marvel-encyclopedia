output "role_arn" {
  description = "IAM role ARN assigned to EKS workloads."
  value       = aws_iam_role.workload.arn
}

output "role_name" {
  description = "IAM role name assigned to EKS workloads."
  value       = aws_iam_role.workload.name
}
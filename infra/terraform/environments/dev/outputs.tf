output "aws_region" {
  description = "AWS deployment region."
  value       = var.aws_region
}

output "vpc_id" {
  description = "Project VPC ID."
  value       = module.network.vpc_id
}

output "public_subnet_ids" {
  description = "Public subnet IDs."
  value       = module.network.public_subnet_ids
}

output "private_subnet_ids" {
  description = "Private subnet IDs."
  value       = module.network.private_subnet_ids
}

output "eks_cluster_name" {
  description = "EKS cluster name."
  value       = module.eks.cluster_name
}

output "eks_cluster_endpoint" {
  description = "EKS API endpoint."
  value       = module.eks.cluster_endpoint
}

output "cpu_node_group_name" {
  description = "CPU node group name."
  value       = module.eks.cpu_node_group_name
}

output "gpu_node_group_name" {
  description = "GPU node group name, null when disabled."
  value       = module.eks.gpu_node_group_name
}

output "gpu_node_group_enabled" {
  description = "Whether the GPU node group is enabled."
  value       = var.enable_gpu_node_group
}

output "ecr_repository_urls" {
  description = "ECR repository URLs."
  value       = module.ecr.repository_urls
}

output "s3_bucket_name" {
  description = "RAG data bucket name."
  value       = module.s3.bucket_id
}

output "github_actions_role_arn" {
  description = "GitHub Actions IAM role ARN."
  value       = module.iam.github_actions_role_arn
}

output "workload_role_arn" {
  description = "IAM role used by EKS workloads."
  value       = module.workload_iam.role_arn
}
locals {
  common_tags = {
    Project     = var.project_name
    Environment = var.environment
    ManagedBy   = "Terraform"
  }

  public_subnet_cidrs = [
    for index in range(length(var.availability_zones)) :
    cidrsubnet(var.vpc_cidr, 8, index)
  ]

  private_subnet_cidrs = [
    for index in range(length(var.availability_zones)) :
    cidrsubnet(var.vpc_cidr, 8, index + 10)
  ]
}

module "network" {
  source = "../../modules/network"

  name               = "${var.project_name}-${var.environment}"
  vpc_cidr           = var.vpc_cidr
  availability_zones = var.availability_zones

  public_subnet_cidrs  = local.public_subnet_cidrs
  private_subnet_cidrs = local.private_subnet_cidrs
  enable_vpc_endpoints = var.enable_vpc_endpoints
  enable_nat_gateway   = false
  single_nat_gateway   = var.single_nat_gateway

  tags = local.common_tags
}

module "ecr" {
  source = "../../modules/ecr"

  project_name     = var.project_name
  repository_names = ["api", "ingestor"]

  tags = local.common_tags
}

module "s3" {
  source = "../../modules/s3"

  project_name = var.project_name
  bucket_name  = var.s3_bucket_name

  tags = local.common_tags
}

module "eks" {
  source = "../../modules/eks"

  cluster_name                         = var.eks_cluster_name
  kubernetes_version                   = var.kubernetes_version
  cluster_endpoint_public_access       = var.cluster_endpoint_public_access
  cluster_endpoint_public_access_cidrs = var.cluster_endpoint_public_access_cidrs
  private_subnet_ids                   = module.network.private_subnet_ids

  cpu_instance_type = var.cpu_instance_type
  cpu_min_size      = var.cpu_min_size
  cpu_desired_size  = var.cpu_desired_size
  cpu_max_size      = var.cpu_max_size

  enable_gpu_node_group = var.enable_gpu_node_group
  gpu_instance_type     = var.gpu_instance_type
  gpu_min_size          = var.gpu_min_size
  gpu_desired_size      = var.gpu_desired_size
  gpu_max_size          = var.gpu_max_size
  gpu_private_subnet_ids = [
    module.network.private_subnet_ids[0],
    module.network.private_subnet_ids[1]
  ]
  tags = local.common_tags
}

module "iam" {
  source = "../../modules/iam"

  project_name      = var.project_name
  github_repository = var.github_repository
  github_branch     = var.github_branch

  ecr_repository_arns = values(module.ecr.repository_arns)
  eks_cluster_arn     = module.eks.cluster_arn

  tags = local.common_tags
}

module "workload_iam" {
  source = "../../modules/workload-iam"

  name        = "${var.project_name}-${var.environment}-workload"
  bucket_arn  = module.s3.bucket_arn
  cluster_arn = module.eks.cluster_arn

  tags = local.common_tags
}

resource "aws_eks_addon" "pod_identity_agent" {
  cluster_name = module.eks.cluster_name
  addon_name   = "eks-pod-identity-agent"

  tags = local.common_tags
}

resource "aws_eks_pod_identity_association" "api" {
  cluster_name    = module.eks.cluster_name
  namespace       = "marvel-rag"
  service_account = "marvel-rag-api"
  role_arn        = module.workload_iam.role_arn

  depends_on = [aws_eks_addon.pod_identity_agent]
}

resource "aws_eks_pod_identity_association" "ingestor" {
  cluster_name    = module.eks.cluster_name
  namespace       = "marvel-rag"
  service_account = "marvel-rag-ingestor"
  role_arn        = module.workload_iam.role_arn

  depends_on = [aws_eks_addon.pod_identity_agent]
}
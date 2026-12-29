
variable "aws_region" {
  description = "AWS region for the development environment."
  type        = string
  default     = "ap-south-1"
}

variable "project_name" {
  description = "Project name used for resource naming and tagging."
  type        = string
  default     = "marvel-rag"
}

variable "environment" {
  description = "Deployment environment."
  type        = string
  default     = "dev"
}

variable "vpc_cidr" {
  description = "CIDR block for the development VPC."
  type        = string
  default     = "10.0.0.0/16"
}

variable "availability_zones" {
  description = "Availability zones for subnet placement."
  type        = list(string)
  default     = ["ap-south-1a", "ap-south-1b", "ap-south-1c"]

  validation {
    condition     = length(var.availability_zones) >= 2
    error_message = "At least two availability zones are required."
  }

  validation {
    condition     = length(distinct(var.availability_zones)) == length(var.availability_zones)
    error_message = "Availability zones must be unique."
  }
}

variable "eks_cluster_name" {
  description = "Name of the intended development EKS cluster."
  type        = string
  default     = "marvel-rag-dev"
}

variable "kubernetes_version" {
  description = "Kubernetes version intended for EKS."
  type        = string
  default     = "1.37"
}

variable "cpu_instance_type" {
  description = "Instance type intended for CPU worker nodes."
  type        = string
  default     = "m6i.large"
}

variable "cpu_min_size" {
  description = "Minimum CPU node group size."
  type        = number
  default     = 1
}

variable "cpu_desired_size" {
  description = "Desired CPU node group size."
  type        = number
  default     = 2
}

variable "cpu_max_size" {
  description = "Maximum CPU node group size."
  type        = number
  default     = 3
}

variable "enable_gpu_node_group" {
  description = "Whether the GPU node group should be enabled."
  type        = bool
  default     = false
}

variable "gpu_instance_type" {
  description = "Instance type intended for GPU worker nodes."
  type        = string
  default     = "g5.xlarge"
}

variable "gpu_min_size" {
  description = "Minimum GPU node group size."
  type        = number
  default     = 0
}

variable "gpu_desired_size" {
  description = "Desired GPU node group size."
  type        = number
  default     = 0
}

variable "gpu_max_size" {
  description = "Maximum GPU node group size."
  type        = number
  default     = 1
}

variable "single_nat_gateway" {
  description = "Whether to use one NAT gateway when NAT is enabled."
  type        = bool
  default     = true
}

variable "github_repository" {
  description = "GitHub repository authorized for deployment."
  type        = string
  default     = "madhavkulkarni1/marvel-encyclopedia"
}

variable "github_branch" {
  description = "Git branch authorized to assume the deployment role."
  type        = string
  default     = "main"
}

variable "s3_bucket_name" {
  description = "Globally unique name for the Marvel RAG data bucket."
  type        = string
  default     = "marvel-rag-dev-data-739902611371"
}

variable "enable_vpc_endpoints" {
  description = "Whether to create VPC endpoints. Enabling interface endpoints incurs charges."
  type        = bool
  default     = false
}

variable "cluster_endpoint_public_access" {
  description = "Whether the EKS API endpoint should be publicly accessible."
  type        = bool
  default     = false
}

variable "cluster_endpoint_public_access_cidrs" {
  description = "Approved source CIDRs for public EKS API access."
  type        = list(string)
  default     = []

  validation {
    condition = (
      !var.cluster_endpoint_public_access ||
      length(var.cluster_endpoint_public_access_cidrs) > 0
    )
    error_message = "At least one approved CIDR must be provided when public EKS access is enabled."
  }
}

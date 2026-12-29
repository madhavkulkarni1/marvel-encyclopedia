
variable "cluster_name" {
  description = "Name of the EKS cluster."
  type        = string
}

variable "kubernetes_version" {
  description = "Kubernetes version for the EKS cluster."
  type        = string
}

variable "private_subnet_ids" {
  description = "Private subnet IDs for the EKS cluster and worker nodes."
  type        = list(string)

  validation {
    condition     = length(var.private_subnet_ids) >= 2
    error_message = "At least two private subnet IDs are required."
  }
}

variable "cluster_endpoint_public_access" {
  description = "Whether the EKS Kubernetes API endpoint is publicly accessible."
  type        = bool
  default     = false
}

variable "cluster_endpoint_public_access_cidrs" {
  description = "Allowed public source CIDRs for the EKS API endpoint."
  type        = list(string)
  default     = []

  validation {
    condition = (
      !var.cluster_endpoint_public_access ||
      length(var.cluster_endpoint_public_access_cidrs) > 0
    )
    error_message = "At least one allowed CIDR must be provided when public EKS endpoint access is enabled."
  }
}

variable "cpu_instance_type" {
  description = "EC2 instance type for CPU worker nodes."
  type        = string
}

variable "cpu_min_size" {
  description = "Minimum number of CPU worker nodes."
  type        = number

  validation {
    condition     = var.cpu_min_size >= 0
    error_message = "CPU minimum size cannot be negative."
  }
}

variable "cpu_desired_size" {
  description = "Desired number of CPU worker nodes."
  type        = number
}

variable "cpu_max_size" {
  description = "Maximum number of CPU worker nodes."
  type        = number
}

variable "enable_gpu_node_group" {
  description = "Whether to create the GPU managed node group."
  type        = bool
  default     = false
}

variable "gpu_instance_type" {
  description = "EC2 instance type for GPU worker nodes."
  type        = string
}

variable "gpu_min_size" {
  description = "Minimum number of GPU worker nodes."
  type        = number
  default     = 0
}

variable "gpu_desired_size" {
  description = "Desired number of GPU worker nodes."
  type        = number
  default     = 0
}

variable "gpu_max_size" {
  description = "Maximum number of GPU worker nodes."
  type        = number
  default     = 1
}

variable "gpu_private_subnet_ids" {
  description = "Private subnet IDs in Availability Zones supporting GPU instances."
  type        = list(string)

  validation {
    condition     = length(var.gpu_private_subnet_ids) >= 1
    error_message = "At least one GPU-compatible private subnet is required."
  }
}

variable "tags" {
  description = "Common resource tags."
  type        = map(string)
  default     = {}
}


# Marvel RAG Infrastructure

Terraform infrastructure definitions for the Marvel Encyclopedia RAG platform.

## Status

The Phase 3 Terraform configurations have passed local formatting and validation.

**No AWS infrastructure has been provisioned as part of this phase.** The configurations are being developed and validated locally. Deployment is intentionally deferred because the project currently has a zero-budget constraint.

## Architecture

The intended AWS architecture includes:

- **VPC:** Public and private subnets across multiple Availability Zones.
- **EKS:** Kubernetes control plane with a CPU managed node group and an optional GPU node group.
- **ECR:** Private container repositories for the API and ingestor images.
- **S3:** Private object storage for application data.
- **IAM:** GitHub Actions OIDC role and workload IAM role for EKS Pod Identity.
- **Terraform state:** A separate S3 bucket configuration for future remote state storage.

## Directory Structure

```text
infra/terraform/
├── bootstrap/
│   ├── main.tf
│   ├── outputs.tf
│   ├── providers.tf
│   ├── variables.tf
│   └── versions.tf
├── environments/
│   └── dev/
│       ├── main.tf
│       ├── outputs.tf
│       ├── providers.tf
│       ├── variables.tf
│       └── versions.tf
└── modules/
    ├── ecr/
    ├── eks/
    ├── iam/
    ├── network/
    ├── s3/
    └── workload-iam/
```

## Modules

| Module | Responsibility |
|---|---|
| `network` | VPC, public/private subnets, route tables, internet gateway, optional NAT and VPC endpoints |
| `eks` | EKS cluster, control-plane IAM role, CPU node group and optional GPU node group |
| `ecr` | Private API and ingestor repositories, image scanning, immutable tags and lifecycle policy |
| `iam` | GitHub Actions OIDC provider and scoped CI role |
| `s3` | Private application data bucket, encryption, versioning and TLS enforcement |
| `workload-iam` | IAM role and S3 permissions for EKS workloads |

## Development Configuration

The development root currently uses:

- AWS region: `ap-south-1`
- EKS Kubernetes version: `1.37`
- CPU instance type: `m6i.large`
- GPU instance type: `g5.xlarge`
- GPU node group: disabled by default
- NAT Gateway: disabled
- VPC endpoints: disabled
- EKS public API endpoint: disabled by default

The GPU node group is optional and restricted to the configured Availability Zones where the selected instance type was found to be offered.

## Important Deployment Prerequisites

The current defaults are not a complete deployable EKS network configuration.

Private EKS nodes need a supported path to reach AWS services and retrieve container images. With NAT and VPC endpoints disabled, node bootstrapping and image pulls are likely to fail.

Enabling NAT Gateways or interface VPC endpoints introduces ongoing AWS charges. These must not be enabled under the current zero-budget constraint.

The private-only EKS API endpoint also requires private network connectivity for Kubernetes administration. A workstation without VPC connectivity cannot directly access it.

GPU capacity is not guaranteed by an instance offering. The AWS account must have sufficient service quota and regional capacity before a GPU node group can be deployed.

## Security Controls

The Terraform definitions include:

- Private S3 buckets with public access blocked.
- S3 bucket versioning and server-side encryption.
- TLS-only S3 bucket policies.
- ECR image tag immutability and image scanning.
- GitHub Actions OIDC trust restricted to the configured repository and branch.
- Scoped ECR publishing permissions.
- EKS Pod Identity associations for application workloads.
- A state bucket configured with deletion protection and versioning.

The GitHub Actions IAM role currently has ECR publishing and EKS cluster-description permissions. Kubernetes deployment authorization must be configured separately before CI/CD can deploy workloads to EKS.

The workload IAM configuration currently shares one role between the API and ingestor service accounts. Separate workload roles would provide stronger permission isolation in a later hardening phase.

## Local Validation

Run these commands from the repository root using Terraform 1.10 or later.

Format and validate the development environment:

```powershell
terraform -chdir=infra/terraform/environments/dev fmt -recursive
terraform -chdir=infra/terraform/environments/dev validate
terraform -chdir=infra/terraform/environments/dev fmt -check -recursive
```

Format and validate the bootstrap configuration:

```powershell
terraform -chdir=infra/terraform/bootstrap fmt -recursive
terraform -chdir=infra/terraform/bootstrap validate
terraform -chdir=infra/terraform/bootstrap fmt -check -recursive
```

Initialize providers for local validation without configuring the remote backend:

```powershell
terraform -chdir=infra/terraform/environments/dev init -backend=false
```

These commands validate Terraform configuration. They do not prove that AWS deployment will succeed.

## Cost and Deployment Policy

This phase is limited to local code authoring, formatting, validation and source control.

Do not run:

- `terraform apply`
- `terraform destroy`
- AWS resource-creation commands
- Terraform plans that contact AWS or create deployment artifacts

NAT Gateways, interface VPC endpoints, EKS clusters, EC2 instances, load balancers and other AWS resources can incur charges.

Any future deployment requires an explicit budget decision, quota review, security review and deployment approval.

## Future Work

1. Complete EKS network connectivity design.
2. Configure Kubernetes access entries and deployment authorization.
3. Separate workload IAM roles where appropriate.
4. Complete Helm deployment configuration.
5. Implement GitHub Actions CI/CD with OIDC.
6. Review Terraform remote-state backend configuration before any deployment.
7. Perform deployment testing only after budget and infrastructure approval.

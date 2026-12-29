locals {
  common_tags = merge(var.tags, {
    Project = var.project_name
  })

  github_subject = "repo:${var.github_repository}:ref:refs/heads/${var.github_branch}"
}

# GitHub Actions OIDC identity provider

resource "aws_iam_openid_connect_provider" "github" {
  url = "https://token.actions.githubusercontent.com"

  client_id_list = [
    "sts.amazonaws.com"
  ]

  # GitHub Actions OIDC root CA thumbprint.
  # Review this value against current AWS/GitHub guidance before deployment.
  thumbprint_list = [
    "6938fd4d98bab03faadb97b34396831e3780aea1"
  ]

  tags = merge(local.common_tags, {
    Name = "${var.project_name}-github-oidc"
  })
}

# GitHub Actions deployment role

resource "aws_iam_role" "github_actions" {
  name = "${var.project_name}-github-actions"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"

    Statement = [
      {
        Effect = "Allow"

        Principal = {
          Federated = aws_iam_openid_connect_provider.github.arn
        }

        Action = "sts:AssumeRoleWithWebIdentity"

        Condition = {
          StringEquals = {
            "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
            "token.actions.githubusercontent.com:sub" = local.github_subject
          }
        }
      }
    ]
  })

  tags = local.common_tags
}

# Permissions for pushing images to the project's ECR repositories

resource "aws_iam_role_policy" "github_ecr_push" {
  name = "${var.project_name}-github-ecr-push"
  role = aws_iam_role.github_actions.id

  policy = jsonencode({
    Version = "2012-10-17"

    Statement = [
      {
        Sid    = "ECRAuthorization"
        Effect = "Allow"

        Action = [
          "ecr:GetAuthorizationToken"
        ]

        Resource = "*"
      },
      {
        Sid    = "ECRRepositoryPush"
        Effect = "Allow"

        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:BatchGetImage",
          "ecr:CompleteLayerUpload",
          "ecr:DescribeRepositories",
          "ecr:InitiateLayerUpload",
          "ecr:PutImage",
          "ecr:UploadLayerPart"
        ]

        Resource = var.ecr_repository_arns
      }
    ]
  })
}

# Permission to retrieve EKS cluster connection metadata.
# This does not grant Kubernetes API access.

resource "aws_iam_role_policy" "github_eks_describe" {
  name = "${var.project_name}-github-eks-describe"
  role = aws_iam_role.github_actions.id

  policy = jsonencode({
    Version = "2012-10-17"

    Statement = [
      {
        Effect = "Allow"

        Action = [
          "eks:DescribeCluster"
        ]

        Resource = var.eks_cluster_arn
      }
    ]
  })
}
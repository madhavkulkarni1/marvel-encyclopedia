
data "aws_caller_identity" "current" {}

resource "aws_iam_role" "workload" {
  name = "${var.name}-s3-workload"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"

    Statement = [
      {
        Sid    = "AllowSpecificEKSClusterPodIdentity"
        Effect = "Allow"

        Principal = {
          Service = "pods.eks.amazonaws.com"
        }

        Action = [
          "sts:AssumeRole",
          "sts:TagSession"
        ]

        Condition = {
          StringEquals = {
            "aws:SourceAccount" = data.aws_caller_identity.current.account_id
          }

          ArnEquals = {
            "aws:SourceArn" = var.cluster_arn
          }
        }
      }
    ]
  })

  tags = merge(var.tags, {
    Name = "${var.name}-s3-workload"
  })
}

resource "aws_iam_role_policy" "s3_access" {
  name = "${var.name}-s3-access"
  role = aws_iam_role.workload.id

  policy = jsonencode({
    Version = "2012-10-17"

    Statement = [
      {
        Sid    = "ListBucket"
        Effect = "Allow"

        Action = [
          "s3:ListBucket"
        ]

        Resource = var.bucket_arn
      },
      {
        Sid    = "ReadWriteObjects"
        Effect = "Allow"

        Action = [
          "s3:GetObject",
          "s3:PutObject"
        ]

        Resource = "${var.bucket_arn}/*"
      }
    ]
  })
}

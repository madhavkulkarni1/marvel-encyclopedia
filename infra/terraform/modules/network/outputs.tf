output "vpc_id" {
  description = "ID of the VPC."
  value       = aws_vpc.this.id
}

output "vpc_cidr_block" {
  description = "CIDR block of the VPC."
  value       = aws_vpc.this.cidr_block
}

output "public_subnet_ids" {
  description = "IDs of public subnets."
  value       = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  description = "IDs of private subnets."
  value       = aws_subnet.private[*].id
}

output "availability_zones" {
  description = "Availability zones used by the network."
  value       = var.availability_zones
}

output "nat_gateway_ids" {
  description = "IDs of NAT Gateways. Empty when NAT is disabled."
  value       = aws_nat_gateway.this[*].id
}
output "vpc_endpoint_security_group_id" {
  description = "Security group ID for interface endpoints, null when disabled."
  value       = try(aws_security_group.vpc_endpoints[0].id, null)
}
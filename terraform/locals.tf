data "aws_caller_identity" "current" {}

data "aws_region" "current" {}

data "aws_availability_zones" "available" {
  state = "available"
}

# Used only when admin_cidr is left empty, so the default is the smallest
# possible allow-list (this machine) rather than 0.0.0.0/0.
data "http" "my_ip" {
  count = var.admin_cidr == null ? 1 : 0
  url   = "https://checkip.amazonaws.com"
}

locals {
  name_prefix = "${var.project}-${var.environment}"
  account_id  = data.aws_caller_identity.current.account_id
  region      = data.aws_region.current.region
  ssm_prefix  = "/${var.project}/${var.environment}"

  admin_cidr = var.admin_cidr != null ? var.admin_cidr : "${chomp(data.http.my_ip[0].response_body)}/32"

  azs                  = slice(data.aws_availability_zones.available.names, 0, 2)
  vpc_cidr             = "10.42.0.0/16"
  public_subnet_cidrs  = ["10.42.0.0/20", "10.42.16.0/20"]
  private_subnet_cidrs = ["10.42.32.0/20", "10.42.48.0/20"]

  tags = {
    Project     = var.project
    Environment = var.environment
    ManagedBy   = "terraform"
    Owner       = var.owner
    CostCenter  = var.cost_center
  }
}

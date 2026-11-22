terraform {
  required_version = ">= 1.6.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.60, < 7.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.4"
    }
    http = {
      source  = "hashicorp/http"
      version = "~> 3.4"
    }
  }

  # Remote state is recommended before a second person or CI runs this.
  # Create the bucket/table first (see README), then uncomment:
  #
  # backend "s3" {
  #   bucket         = "ticketdesk-tfstate-<account-id>"
  #   key            = "ticketdesk/dev/terraform.tfstate"
  #   region         = "ap-south-1"
  #   dynamodb_table = "ticketdesk-tfstate-lock"
  #   encrypt        = true
  # }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = local.tags
  }
}

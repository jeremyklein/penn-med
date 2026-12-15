terraform {
  required_version = ">= 1.5"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
  backend "s3" {
    key     = "dev/terraform.tfstate"
    region  = "us-east-1"
    encrypt = true
    # bucket and dynamodb_table are passed at init: see README, "Hosted demo".
  }
}

# Next to the CloudHub region the Anypoint gateway runs in (usa-e2).
provider "aws" {
  region = "us-east-2"
  default_tags {
    tags = { Project = "pennmed-demo", Environment = "dev", ManagedBy = "terraform" }
  }
}

module "demo_host" {
  source           = "../../modules/demo_host"
  name             = "pennmed-demo-dev"
  ssh_public_key   = var.ssh_public_key
  ssh_cidr         = var.ssh_cidr
  zone_name        = var.zone_name
  app_host         = "${var.app_label}.${var.zone_name}"
  tools_host       = "${var.app_label}-tools.${var.zone_name}"
  parameter_prefix = "/pennmed-demo/dev"
}

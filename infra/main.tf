terraform {
  required_version = ">= 1.6"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    external = {
      source  = "hashicorp/external"
      version = "~> 2.3"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project = "aws-resilient-iot"
      Env     = local.env
    }
  }
}

variable "region" {
  type    = string
  default = "ap-southeast-2"
}

variable "consumer_zip" {
  description = "Lambda artifact built by B (T2.1@code)."
  type        = string
  default     = "../dist/consumer.zip"
}

locals {
  # The workspace name is the environment: `terraform workspace select dev`.
  # Each workspace keeps its own state file, so dev and prod never share state.
  env    = terraform.workspace
  prefix = "cc-${local.env}"

  # Put each device's files in .local/certs/<device_id>/ (device_cert.crt, private.key).
  # This folder is ignored by Git; only device_cert.crt is read here, never the key.
  certs_dir = "${path.module}/../.local/certs"

  # Inventory devices of this environment that already have a certificate file.
  inventory = jsondecode(file("${path.module}/inventory.json"))
  devices = {
    for d in local.inventory.devices : d.device_id => d
    if d.env == local.env && fileexists("${local.certs_dir}/${d.device_id}/device_cert.crt")
  }
}

data "aws_caller_identity" "me" {}

# Stops `apply` in the "default" workspace, which would create resources named cc-default-*.
resource "terraform_data" "env_check" {
  lifecycle {
    precondition {
      condition     = contains(["dev", "prod"], local.env)
      error_message = "Select an environment first: terraform workspace select dev"
    }
  }
}

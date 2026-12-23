terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.region
}

module "network" {
  source = "./modules/network"
}

module "database" {
  source = "./modules/database"
}

module "cluster" {
  source = "./modules/cluster"
}

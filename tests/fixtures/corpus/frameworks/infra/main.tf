resource "aws_db_instance" "main" {}

data "aws_ami" "base" {}

module "vpc" {
  source = "./vpc"
}

provider "aws" {}

provider "aws" {
  region = "us-east-1"
}

data "aws_ami" "runtime" {
  most_recent = true
}

resource "aws_db_instance" "orders" {
  engine         = "postgres"
  instance_class = "db.t4g.micro"
}

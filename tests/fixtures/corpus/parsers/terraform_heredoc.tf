terraform {
  required_version = ">= 1.5"
}

resource "aws_iam_policy" "reader" {
  name   = "reader"
  policy = <<-EOT
  {
    "Version": "2012-10-17",
    "Statement": [{ "Effect": "Allow" }]
  }
  EOT
}

variable "region" {
  type = string
}

locals {
  banner = <<EOT
}}} not a brace {
EOT
}

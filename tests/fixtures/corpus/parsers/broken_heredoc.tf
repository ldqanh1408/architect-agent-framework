variable "region" {
  type = string
}

resource "aws_iam_policy" "open" {
  policy = <<-EOT
  { "Effect": "Allow" }
}

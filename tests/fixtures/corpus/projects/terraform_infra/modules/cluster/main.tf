resource "aws_eks_cluster" "shop" {
  name = "shop"
  role_arn = "arn:aws:iam::000000000000:role/eks"
}

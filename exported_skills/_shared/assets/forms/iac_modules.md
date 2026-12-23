# Form Guidance: iac_modules

## Class
Page Class: `infrastructure_topology`

## Purpose
Infrastructure-as-Code modules, cloud resources and parameters.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `terraform` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `terraform`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```terraform
module "vpc" {
  source = "./modules/networking"
  cidr_block = "10.0.0.0/16"
  environment = var.environment
}

module "compute_cluster" {
  source = "./modules/k8s_cluster"
  vpc_id = module.vpc.vpc_id
  node_count = var.node_count
}
```

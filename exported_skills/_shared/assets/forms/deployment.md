# Form Guidance: deployment

## Class
Page Class: `diagram`

## Purpose
Deployment topology diagram showing nodes and infrastructure.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `mermaid` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `mermaid`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```mermaid
C4Deployment
  title Deployment Diagram
  Deployment_Node(cloud, "Cloud Provider", "AWS/GCP") {
    Deployment_Node(k8s, "Kubernetes Cluster") {
      Container(svc, "Service Pod", "Docker")
    }
    Deployment_Node(db_node, "Managed DB") {
      ContainerDb(db, "PostgreSQL")
    }
  }
```

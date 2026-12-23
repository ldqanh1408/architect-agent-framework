# Form Guidance: cluster_manifests

## Class
Page Class: `infrastructure_topology`

## Purpose
Cluster container manifests, resource limits and ingress.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `yaml` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `yaml`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: core-service
spec:
  replicas: 3
  template:
    spec:
      containers:
      - name: app
        image: core-service:v1.0.0
        resources:
          limits:
            cpu: "1"
            memory: 512Mi
```

# Infrastructure Operations Runbook

The Postgres cluster SHALL run in multi-AZ configuration with automated failover tested quarterly.
During an incident, the on-call engineer MUST freeze Terraform applies and execute rollback to the prior state revision.

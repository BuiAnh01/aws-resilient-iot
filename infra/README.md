# Infrastructure · Deployment and operations

## Purpose

C owns IAM/service gates, Terraform, CI, metrics/alarms, dev rebuilds and handoff. B owns account/Budgets and supports access work. No cloud resources or CI configuration have been created here.

## Before starting

Check actual account, region, permissions, credit, service availability and quotas. Learn roles/policies, Terraform state, CI and why a plan is not a deployment. Agree on B's schema/artifact and A/B's configuration needs. Do not assume credits or a free tier cover usage.

## Suggested first steps

1. Verify individual access/MFA and cost visibility; record passed and blocked service gates.
2. List the minimum resources for the chosen data flow and which principal needs each permission.
3. Draft infrastructure for one small end-to-end slice; review before creating dev resources.
4. Add CI after local build/test commands exist. Derive metrics/alarms from controlled, real failures.

Possible files include `main.tf`, `variables.tf` and `outputs.tf`. Add CI under `.github/workflows/` when implementation is ready; neither files nor that directory need to exist initially.

## Outputs and verification

Build P0 from a clean clone and rebuild real dev infrastructure with the actual consumer artifact. Record elapsed time and manual steps. Deliver non-secret endpoint/resource configuration, fault-triggered alarm history and a cleanup procedure. The current scope targets ALARM within five minutes; phone delivery is deferred. Keep state, certificates, private keys and credentials outside Git; do not place private keys in Terraform state. A plan alone does not verify a rebuild.

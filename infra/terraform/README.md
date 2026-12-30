# Terraform — ReelMe control plane

Creates the production control plane: VPC (public ALB subnets + private data subnets),
Postgres 16 with PostGIS (RLS enforced by `services/cloud_api/db/migrations/0002_rls_policies.sql`),
the tenant-isolated media bucket (SSE-KMS, versioning, public access blocked, DPDP retention),
KMS keys, Secrets Manager entry, ECS cluster + task role and per-service CloudWatch log groups.

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars   # edit environment/region
terraform init -backend-config=...             # remote state is mandatory
terraform plan
terraform apply
```

Notes
- The safety kernel is **not** deployed here: it runs with the aircraft inside the companion
  process group (`drone_control_arbiter.safety_kernel`). Cloud infra is control plane only.
- `db_multi_az` and `deletion_protection` must stay enabled in `production`; the IaC gate
  (`infra/ci/check_iac.py`) enforces their presence.
- Images are built and signed by CI; this stack only references them by immutable tag.

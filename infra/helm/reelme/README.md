# Helm chart — ReelMe control plane

Deploys the gateway, cloud API and render workers with production hardening defaults:

* non-root `runAsUser: 10001`, `readOnlyRootFilesystem`, `allowPrivilegeEscalation: false`,
  all capabilities dropped, `automountServiceAccountToken: false`;
* resource requests/limits per service, liveness/readiness probes, `maxUnavailable: 0`
  rolling updates and a 30 s termination grace period;
* HPA on CPU, PodDisruptionBudget (`minAvailable: 1`) and a default-deny NetworkPolicy that
  only admits ingress-nginx on the service ports;
* secrets are never templated from values — an existing Secret must be supplied.

```bash
helm upgrade --install reelme infra/helm/reelme \
  --namespace reelme-prod --create-namespace \
  --set image.tag=$GIT_SHA \
  --set telemetry.otelEndpoint=http://otel-collector.observability:4318
```

`helm lint`/`helm template` are run in CI where the binary exists; `infra/ci/check_iac.py`
validates chart structure, that every `.Values.*` path a template uses is defined, and that
the hardening keys above are still present — so a downgrade fails the build.

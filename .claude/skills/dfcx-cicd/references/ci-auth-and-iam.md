# CI/CD Authentication, IAM & Security Posture for Dialogflow CX

Reference for configuring keyless authentication, least-privilege IAM, and CI/CD runner variables across GitHub Actions, Google Cloud Build, or GitLab CI.

---

## 1. Keyless Authentication (Workload Identity Federation)

Never store static Service Account JSON keys (`GCP_SA_KEY`) in CI/CD secrets. Use **OIDC / Workload Identity Federation (WIF)** (or the native attached Service Account in Cloud Build).

### Required GCP APIs
Enable in each target GCP project:
- `dialogflow.googleapis.com`
- `storage.googleapis.com`
- `iam.googleapis.com`
- `iamcredentials.googleapis.com`
- `sts.googleapis.com`

### Exact IAM Roles Matrix (Verified with `dfcx-scrapi==2.0.0`)

| Principal | Required Role(s) | Scope | Why |
| :--- | :--- | :--- | :--- |
| **CI/CD Service Account** (e.g. `dfcx-cicd-runner@<proj>.iam.gserviceaccount.com`) | `roles/dialogflow.admin`<br/>`roles/storage.objectAdmin`<br/>`roles/serviceusage.serviceUsageConsumer` | Target GCP Project (or bucket-scoped Storage role) | Manage DFCX agents/versions/environments/tests, upload/download GCS artifacts & backups, and honor `dfcx-scrapi`'s `quota_project_id` gRPC header. |
| **WIF Federated PrincipalSet** (`principalSet://iam.googleapis.com/projects/<num>/locations/global/workloadIdentityPools/<pool>/attribute.repository/<owner>/<repo>`) | `roles/iam.workloadIdentityUser` | On the CI/CD Service Account | Allows GitHub/GitLab OIDC tokens from that exact repo to impersonate the SA. |
| **WIF Federated PrincipalSet** (same as above) | `roles/serviceusage.serviceUsageConsumer` | Target GCP Project | **Critical for `dfcx-scrapi`:** `ScrapiBase._set_region()` attaches `quota_project_id`, causing `google-auth` to send `x-goog-user-project` on `iamcredentials.googleapis.com` during WIF token exchange. Without this role, WIF impersonation fails with `403 USER_PROJECT_DENIED`. |

---

## 2. Variables vs. Secrets Posture

| Value Type | Examples | Recommended Storage |
| :--- | :--- | :--- |
| **Non-sensitive resource identifiers** | `GCP_WIF_PROVIDER` (use immutable **project number**, not project ID), `GCP_WIF_SERVICE_ACCOUNT`, `GCP_PROJECT_ID`, `DFCX_LOCATION`, `DFCX_BACKUP_BUCKET`, `DFCX_*_AGENT_ID` | **CI Repository / Environment Variables (`vars`)** — security comes from OIDC + IAM CEL conditions, not hiding resource names. |
| **Real credentials / secrets** | Webhook bearer tokens, third-party API keys, mTLS certs | **Google Cloud Secret Manager** (fetched at runtime via short-lived WIF token) or CI Environment Secrets. Never commit or place in plain Variables. |

### Production Hardening (Recommended for Customer Prod)
- Use **separate GCP projects and separate Service Accounts** per environment (`dev`, `test`, `prod`), stored in **environment-scoped CI variables**.
- Add stricter CEL attribute conditions on the Production WIF binding:
  ```cel
  assertion.repository == 'my-org/my-dfcx-repo' && assertion.environment == 'production'
  ```
  This guarantees a Pull Request workflow can *never* mint Production credentials even if a branch modifies workflow files.
- Enable **Required Reviewers** (with **Prevent self-review** checked) on the `production` CI Environment for four-eyes approval.

---

## 3. CI Runner Equivalents

Because all Dialogflow CX logic lives in a portable Python CLI powered by `dfcx-scrapi`, any CI platform is a thin wrapper:

| Capability | GitHub Actions | Google Cloud Build | GitLab CI |
| :--- | :--- | :--- | :--- |
| **GCP Auth** | `google-github-actions/auth@v3` (WIF, Node 24) | Native attached Cloud Build SA (zero WIF needed) | GitLab OIDC -> GCP WIF |
| **PR Gate** | `on: pull_request` | Pull Request trigger | Merge Request pipeline |
| **Approval Gate** | GitHub Environment (`production`) + Required Reviewers | Cloud Build Manual Approval / Cloud Deploy | Manual job (`when: manual`) + Protected Environment |
| **Node 24 Note** | Use `actions/checkout@v7`, `actions/setup-python@v7`, `google-github-actions/auth@v3`, `actions/upload-artifact@v7` | N/A | N/A |

# Dialogflow CX CI/CD with `dfcx-scrapi` & GitHub Actions

A complete, production-patterned demonstration of how to **source-control, validate, test, promote, and roll back Google Cloud Dialogflow CX agents** using **[`dfcx-scrapi`](https://github.com/GoogleCloudPlatform/dfcx-scrapi)** and **GitHub Actions**.

> **Scope:** This repository is strictly for **Dialogflow CX** (`dfcx-scrapi` / `dialogflowcx_v3beta1`), not CX Agent Studio.

---

## Architecture & Promotion Flow

```mermaid
flowchart LR
    DevUI["Dialogflow CX Dev Console<br/>(Conversation Designers)"]
    Export["export-from-dev.yml<br/>JSON_PACKAGE -> Git PR"]
    PR["Pull Request<br/>(Human-Readable JSON Diff)"]
    CI["pr-validate-and-test.yml<br/>Static Lint + validate_agent + Test Cases"]
    Main["main branch"]
    Stg["deploy-staging.yml<br/>Backup -> Restore -> Swap Webhooks -> Flow Versions -> Test"]
    Prod["promote-prod.yml<br/>Approval Gate -> Backup -> Restore -> Prod Webhooks -> Test"]
    Rollback["rollback.yml<br/>Instant Env History or GCS BLOB Restore"]

    DevUI --> Export --> PR --> CI --> Main --> Stg --> Prod
    Stg -.->|"Auto-Rollback on Failure"| Rollback
    Prod -.->|"1-Click or Auto-Rollback"| Rollback
```

### Key Capabilities Demonstrated
1. **Human-Readable GitOps (`JSON_PACKAGE`)**: Agents are exported as deterministic, pretty-printed JSON files under `agent/`, giving reviewers real line-by-line `git diff`s of intents, flows, pages, webhooks, and test cases in every Pull Request.
2. **Shift-Left Quality Gates**: Every PR runs static JSON hygiene checks, Dialogflow CX's native `validate_agent` API, and the full native **Dialogflow CX Test Cases** suite (`batch_run_test_cases`) with intent & transition coverage reporting.
3. **Multi-Environment Promotion**: Separate `dev`, `staging`, and `prod` agents with automated **environment-specific webhook URL substitution**, immutable **Flow Versions**, and **DFCX Environment** deployments.
4. **Safety Nets & 1-Click Rollback**: Every deployment takes a timestamped pre-deploy `BLOB` backup in Cloud Storage. Failures trigger automatic rollback, and operators can roll back on demand via either **previous DFCX Environment history** (instant) or any **GCS snapshot**.
5. **Keyless Authentication**: GitHub Actions authenticates to Google Cloud using **Workload Identity Federation (OIDC)** — zero static Service Account JSON keys.

---

## Repository Layout

```text
.
├── agent/                             # Dialogflow CX JSON_PACKAGE (source of truth in Git)
├── config/
│   └── environments.yaml              # Multi-environment config & webhook URL overrides
├── scripts/
│   ├── dfcx_cicd.py                   # Modular CLI powered by dfcx-scrapi
│   ├── bootstrap_demo_agent.py        # Provisions Dev/Staging/Prod agents + sample flows/tests
│   └── setup_wif.sh                   # Configures GitHub Actions Workload Identity Federation
├── .github/workflows/
│   ├── export-from-dev.yml            # Sync Dev Console changes -> Pull Request
│   ├── pr-validate-and-test.yml       # PR lint, validate_agent, and Test Case regression gate
│   ├── deploy-staging.yml             # Auto-deploy main -> Staging with auto-rollback
│   ├── promote-prod.yml               # Gated manual promotion -> Production
│   └── rollback.yml                   # 1-click rollback (Environment history or GCS snapshot)
├── DEMO_RUNBOOK.md                    # Step-by-step 4-Act live customer demo script
├── requirements.txt
└── .env.example
```

---

## Quickstart

### 1. Local Python Setup (Python 3.11+)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Provision Demo Agents & Backup Bucket
```bash
gcloud auth application-default login
python scripts/bootstrap_demo_agent.py \
  --project-id "<YOUR_GCP_PROJECT_ID>" \
  --location "europe-west2"
```
This idempotently creates:
- A GCS backup & artifact bucket (`<project>-dfcx-cicd-backups`)
- Three Dialogflow CX agents: `dfcx-cicd-demo-dev`, `dfcx-cicd-demo-staging`, `dfcx-cicd-demo-prod`
- A sample Retail Order & Returns agent in `dev` with 2 flows, 4 intents, 3 pages, 1 webhook, and 4 golden Test Cases
- A local `.env` file (gitignored)

### 3. Run the Full CI/CD Loop Locally
```bash
set -a; source .env; set +a

# 1. Export Dev agent as human-readable JSON_PACKAGE into agent/
python scripts/dfcx_cicd.py export --env dev --out agent

# 2. Static lint + live DFCX validate_agent
python scripts/dfcx_cicd.py lint --source agent --env dev

# 3. Backup Staging -> Deploy JSON_PACKAGE -> Swap Webhooks -> Create Flow Versions -> Test
python scripts/dfcx_cicd.py backup --env staging --tag pre-demo
python scripts/dfcx_cicd.py deploy --env staging --source agent --version-tag v1.0.0-stg
python scripts/dfcx_cicd.py test --env staging --use-environment

# 4. List backup snapshots or roll back
python scripts/dfcx_cicd.py list-backups --env staging
python scripts/dfcx_cicd.py rollback --env staging --previous-version
```

### 4. Wire Up GitHub Actions (Keyless WIF)
```bash
./scripts/setup_wif.sh "<YOUR_GCP_PROJECT_ID>" "<GITHUB_OWNER>/<GITHUB_REPO>"
```
Add the printed variables (`GCP_WIF_PROVIDER`, `GCP_WIF_SERVICE_ACCOUNT`, plus the 6 variables from `.env`) under **GitHub Repository -> Settings -> Secrets and variables -> Actions -> Variables**.

Optionally create a GitHub Environment named **`production`** with Required Reviewers to demonstrate human approval gates on `CD: Promote to Production`.

See **[`DEMO_RUNBOOK.md`](DEMO_RUNBOOK.md)** for the full 4-Act customer presentation script.

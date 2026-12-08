# Dialogflow CX CI/CD with `dfcx-scrapi`, GitHub Actions & Claude Code

A complete, production-patterned demonstration of how to **source-control, validate, test, promote, broadcast, and roll back Google Cloud Dialogflow CX agents** using **[`dfcx-scrapi`](https://github.com/GoogleCloudPlatform/dfcx-scrapi)**, **GitHub Actions**, and an agentic **Claude Code skill (`/dfcx-cicd`)**.

> **Scope:** This repository is strictly for **Dialogflow CX** (`dfcx-scrapi` / `dialogflowcx_v3beta1`), not CX Agent Studio.

---

## Architecture & Delivery Flows

```mermaid
flowchart LR
    DevUI["Dev Agent<br/>(Authoring / DRAFT)"]
    PR["Pull Request<br/>(Human-Readable JSON_PACKAGE Diff)"]
    CI["CI: pr-validate-and-test.yml<br/>Lint + validate_agent + Test Cases"]
    Main["main branch"]
    Test["Test Agent<br/>(CD: deploy-test.yml<br/>Backup -> Restore -> Test Webhooks -> Tests)"]
    Prod["Prod Agent<br/>(CD: promote-prod.yml<br/>Approval Gate -> Backup -> Prod Webhooks -> Flow Versions -> Env Tests)"]
    Broadcast["Ops: broadcast-announcement.yml<br/>Change Once -> Dev + Test + Prod"]
    Claude["Claude Code / Agentic CLI<br/>(/dfcx-cicd skill)"]

    DevUI --> PR --> CI --> Main --> Test --> Prod
    Broadcast -.->|"Static Announcements"| DevUI
    Broadcast -.-> Test
    Broadcast -.-> Prod
    Claude -.->|"Conversational CI/CD"| Main
```

### Key Capabilities Demonstrated
1. **Human-Readable GitOps (`JSON_PACKAGE`)**: Agents are exported as deterministic, pretty-printed JSON files under `agent/`, giving reviewers real line-by-line `git diff`s of intents, flows, pages, webhooks, and test cases in every Pull Request.
2. **Customer-Aligned Topology (`Dev → Test → Prod`)**:
   - **`dev`**: Active authoring agent (`DRAFT`).
   - **`test`**: Clone validation agent (`DRAFT` + automated Test webhook URL substitution + full native Test Cases).
   - **`prod`**: Production agent with **tracked Flow Versions** (`Versions.create_version` — all flows or selective `--flows`) deployed to the `Production` DFCX Environment (`Environments.deploy_flow_to_environment`).
3. **Change-Once 3-Environment Broadcast (`deploy-all`)**: Update a static announcement once (`update-announcement`) and roll it out across **Dev + Test + Prod** in one audited step — preserving each environment's own webhook URLs, taking pre-deploy GCS backups, tracking a new Flow Version in Prod, and auto-rolling back on any test failure.
4. **AI-Assisted Operations (`/dfcx-cicd` Skill for Claude Code & Agent Skills)**: Includes `.claude/skills/dfcx-cicd/SKILL.md` (and `.agents/skills/dfcx-cicd` symlink + `CLAUDE.md`) so engineers can drive exports, diffs, tests, promotions, 3-env broadcasts, and rollbacks conversationally from **Claude Code** or any Agent Skills-compatible coding agent.
5. **Keyless Authentication (WIF)**: GitHub Actions authenticates to Google Cloud using **Workload Identity Federation (OIDC)** — zero static Service Account JSON keys.

---

## Repository Layout

```text
.
├── CLAUDE.md                                   # Claude Code project instructions
├── .claude/skills/dfcx-cicd/
│   ├── SKILL.md                                # /dfcx-cicd skill (Claude Code & Agent Skills standard)
│   └── references/demo-prompts.md              # Live natural-language prompts for customer demos
├── .agents/skills/dfcx-cicd -> ../../.claude/skills/dfcx-cicd
├── agent/                                      # Dialogflow CX JSON_PACKAGE (source of truth in Git)
├── config/
│   └── environments.yaml                       # Dev / Test / Prod config & webhook URL overrides
├── scripts/
│   ├── dfcx_cicd.py                            # Modular CLI powered by dfcx-scrapi
│   ├── bootstrap_demo_agent.py                 # Provisions Dev/Test/Prod agents + sample flows/tests
│   └── setup_wif.sh                            # Configures GitHub Actions Workload Identity Federation
├── .github/workflows/
│   ├── export-from-dev.yml                     # Sync Dev Console changes -> Pull Request
│   ├── pr-validate-and-test.yml                # PR lint, validate_agent, and Test Case regression gate
│   ├── deploy-test.yml                         # Auto-deploy main -> Test with auto-rollback
│   ├── promote-prod.yml                        # Gated manual promotion -> Prod (tracks Flow Versions)
│   ├── broadcast-announcement.yml              # Change-once broadcast across Dev + Test + Prod
│   └── rollback.yml                            # 1-click rollback (Prod Flow Version history or GCS BLOB)
├── DEMO_RUNBOOK.md                             # 5-Act live customer presenter script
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

### 3. Run the CI/CD Loop Locally (or via Claude Code `/dfcx-cicd`)
```bash
set -a; source .env; set +a

# 1. Export Dev agent as human-readable JSON_PACKAGE into agent/
python scripts/dfcx_cicd.py export --env dev --out agent

# 2. Static lint + live DFCX validate_agent + Test Cases
python scripts/dfcx_cicd.py lint --source agent --env dev
python scripts/dfcx_cicd.py test --env dev

# 3. Deploy to Test (with pre-deploy backup & Test webhook swap)
python scripts/dfcx_cicd.py backup --env test --tag pre-demo
python scripts/dfcx_cicd.py deploy --env test --source agent
python scripts/dfcx_cicd.py test --env test

# 4. Promote to Prod (creates tracked Flow Versions + Production Environment)
python scripts/dfcx_cicd.py backup --env prod --tag pre-v1.1.0
python scripts/dfcx_cicd.py deploy --env prod --source agent --version-tag v1.1.0
python scripts/dfcx_cicd.py test --env prod --use-environment

# 5. Change-once broadcast of a static announcement across Dev + Test + Prod
python scripts/dfcx_cicd.py update-announcement --text "Hello! Our lines close at 4pm Friday for the holiday. How can I help?"
python scripts/dfcx_cicd.py deploy-all --source agent --version-tag ann-holiday --flows "Default Start Flow"
```

### 4. Wire Up GitHub Actions (Keyless WIF)
```bash
./scripts/setup_wif.sh "<YOUR_GCP_PROJECT_ID>" "<GITHUB_OWNER>/<GITHUB_REPO>"
```
Add `GCP_WIF_PROVIDER`, `GCP_WIF_SERVICE_ACCOUNT`, and the 6 variables from `.env` under **GitHub Repository → Settings → Secrets and variables → Actions → Variables**.

See **[`DEMO_RUNBOOK.md`](DEMO_RUNBOOK.md)** for the full 5-Act customer presentation script (including live Claude Code prompts in [`.claude/skills/dfcx-cicd/references/demo-prompts.md`](.claude/skills/dfcx-cicd/references/demo-prompts.md)).

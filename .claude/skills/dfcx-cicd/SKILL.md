---
name: dfcx-cicd
description: Deploy, validate, test, broadcast, and roll back Google Cloud Dialogflow CX agents across Dev, Test, and Prod using dfcx-scrapi. Use when the user asks to export changes from Dev, lint or run Dialogflow CX Test Cases, promote changes from Dev to Test to Prod (with Flow Versions tracked in Prod), broadcast static announcements across all 3 environments at once, or roll back a Dialogflow CX environment. Strictly for Dialogflow CX (dfcx-scrapi), not CX Agent Studio.
allowed-tools:
  - Bash
  - Read
  - Edit
  - Grep
  - Glob
---

# Dialogflow CX CI/CD Skill (`dfcx-scrapi`)

Operate this repository's Dialogflow CX GitOps lifecycle safely and deterministically using `scripts/dfcx_cicd.py` (backed by `dfcx-scrapi`).

> **Scope:** Classic **Dialogflow CX** (`dfcx-scrapi` / `dialogflowcx_v3beta1`) only — never CX Agent Studio (`cxas-scrapi`).

---

## Topology & Environment Model

| Environment | Role | Flow Versions Tracked? | Webhook Target |
| :--- | :--- | :--- | :--- |
| **`dev`** | Active authoring agent (UI or Git edits) | No (`DRAFT`) | `dev-api...` |
| **`test`** | Pre-production clone for automated validation & regression tests | No (`DRAFT`) | `test-api...` |
| **`prod`** | Production agent with immutable Flow Versions & `Production` Environment | **Yes** (`Versions` + `Environments`) | `api...` |

Two supported delivery modes:
1. **Standard Promotion (`Dev -> Test -> Prod`)**: Author in `dev` (or edit `agent/` JSON) -> export/diff -> lint & test -> deploy to `test` -> confirm & promote to `prod` with a tracked Flow Version tag.
2. **Change-Once Broadcast (`Dev + Test + Prod`)**: For urgent/static changes (e.g. holiday hours, outage announcements, greeting banners) that must land in all three environments in one audited step (`update-announcement` + `deploy-all`).

---

## Mandatory Guardrails (Always Enforce)

1. **Load environment first**: Before running `scripts/dfcx_cicd.py`, verify `.env` or environment variables (`GCP_PROJECT_ID`, `DFCX_DEV_AGENT_ID`, `DFCX_TEST_AGENT_ID` / `DFCX_STAGING_AGENT_ID`, `DFCX_PROD_AGENT_ID`, `DFCX_BACKUP_BUCKET`) are loaded:
   ```bash
   set -a; [ -f .env ] && source .env; set +a
   ```
   Use `.venv/bin/python` if `.venv/` exists, otherwise `python3`.
2. **Never commit secrets or `.env`**: Keep `.env` gitignored and never hardcode GCP project IDs or service account keys in tracked files.
3. **Always lint & test before promoting**: Never deploy to `test` or `prod` if `lint` or `test` fails.
4. **Always back up before mutating `test` or `prod`**: Run `backup` (or use `deploy-all`, which automatically backs up `test` and `prod` and auto-rolls back on failure).
5. **Confirm before touching `prod` or running `deploy-all`**: Show the exact `git diff`, target environment(s), and version tag, and ask the user for explicit approval before executing any `prod` deploy, `deploy-all`, or `rollback`.

---

## Core Workflows

### 1. Sync Changes from Dev Console -> Git
```bash
.venv/bin/python scripts/dfcx_cicd.py export --env dev --out agent
git status --short && git diff --stat agent/
```
Summarize the human-readable JSON diff for the user (changed intents, flows, pages, or test cases).

### 2. Validate & Run Regression Tests
```bash
# Static JSON hygiene + live DFCX validate_agent
.venv/bin/python scripts/dfcx_cicd.py lint --source agent --env dev

# Native Dialogflow CX Test Cases + coverage
.venv/bin/python scripts/dfcx_cicd.py test --env dev
```
If any test case fails, show the exact failing test name and turn diff — do **not** proceed to promotion until fixed.

### 3. Deploy to Test (`Dev -> Test`)
```bash
.venv/bin/python scripts/dfcx_cicd.py backup --env test --tag pre-test-deploy
.venv/bin/python scripts/dfcx_cicd.py deploy --env test --source agent
.venv/bin/python scripts/dfcx_cicd.py lint --source agent --env test
.venv/bin/python scripts/dfcx_cicd.py test --env test
```

### 4. Promote to Production (`Test -> Prod` with Tracked Flow Versions)
*(Requires explicit user confirmation first.)*
```bash
.venv/bin/python scripts/dfcx_cicd.py backup --env prod --tag pre-<version-tag>
# Version all flows, or pass --flows "Default Start Flow" to version only changed flows
.venv/bin/python scripts/dfcx_cicd.py deploy --env prod --source agent --version-tag <version-tag>
.venv/bin/python scripts/dfcx_cicd.py lint --source agent --env prod
.venv/bin/python scripts/dfcx_cicd.py test --env prod --use-environment
```

### 5. Change-Once Broadcast Across All 3 Environments (Static Announcements)
*(Requires explicit user confirmation before executing `deploy-all`.)*
```bash
# Step A: Edit static welcome/announcement once in Git & inspect diff
.venv/bin/python scripts/dfcx_cicd.py update-announcement --source agent --text "<NEW_ANNOUNCEMENT>"
git diff agent/

# Step B: Broadcast across dev -> test -> prod (auto-backups, webhook preservation, Prod Flow Version, auto-rollback on failure)
.venv/bin/python scripts/dfcx_cicd.py deploy-all --source agent --version-tag <ann-tag> --flows "Default Start Flow"
```

### 6. Roll Back `test` or `prod`
*(Requires explicit user confirmation first.)*
- **Instant Prod Flow Version rollback** (using DFCX Environment history):
  ```bash
  .venv/bin/python scripts/dfcx_cicd.py rollback --env prod --previous-version
  .venv/bin/python scripts/dfcx_cicd.py test --env prod --use-environment
  ```
- **GCS BLOB snapshot rollback** (works for `test` or `prod`):
  ```bash
  .venv/bin/python scripts/dfcx_cicd.py list-backups --env prod
  .venv/bin/python scripts/dfcx_cicd.py rollback --env prod --gcs-uri gs://<bucket>/backups/prod/<file>.blob
  .venv/bin/python scripts/dfcx_cicd.py test --env prod
  ```

---

## Reference Prompts
See `references/demo-prompts.md` for ready-to-use natural-language prompts for live customer demonstrations.

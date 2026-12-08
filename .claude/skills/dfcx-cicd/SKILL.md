---
name: dfcx-cicd
description: Design, scaffold, troubleshoot, and operate CI/CD build automation for Google Cloud Dialogflow CX agents using dfcx-scrapi. Use when setting up GitOps source control (JSON_PACKAGE), automated validation and Test Case regression gates, multi-environment promotion (Dev/Test/Prod clones, Flow Versions, Environments), webhook URL substitution, multi-environment broadcasts (e.g. static announcements), keyless Workload Identity Federation auth, or rollbacks for Dialogflow CX. Strictly for classic Dialogflow CX (dfcx-scrapi), not CX Agent Studio.
allowed-tools:
  - Bash
  - Read
  - Edit
  - Write
  - Grep
  - Glob
---

# Dialogflow CX CI/CD & Build Automation (`dfcx-scrapi`)

A portable engineering guide for designing, building, and operating CI/CD pipelines for **Google Cloud Dialogflow CX** agents using **[`dfcx-scrapi`](https://github.com/GoogleCloudPlatform/dfcx-scrapi)**.

> **Scope:** Classic **Dialogflow CX** (`dfcx-scrapi` / `dialogflowcx_v3beta1`) only — never CX Agent Studio (`cxas-scrapi`).

---

## 1. How Dialogflow CX Works with GitOps & `dfcx-scrapi`

### Resource & State Model
- **Hierarchy:** `Project -> Location -> Agent -> Flows -> Pages / TransitionRoutes / EventHandlers`, plus agent-scoped `Intents`, `EntityTypes`, `Webhooks`, `TestCases`, `Environments`, and flow-scoped immutable `Versions`.
- **Two Export Formats (Use Both):**
  - **`JSON_PACKAGE`** (zip of JSON files): Unpack into Git and format deterministically (`indent=2, sort_keys=True`) so every intent, flow, page, webhook, and test case produces a clean, reviewable PR diff.
  - **`BLOB`** (binary archive in GCS): Use for fast, atomic pre-deploy backup snapshots and full-agent rollbacks.
- **Critical `restore_agent` Behavior:**
  - `Agents.restore_agent()` overwrites the target agent's `DRAFT` flows, intents, entities, pages, webhooks, and test cases.
  - It does **not** preserve environment-specific webhook URLs/headers and does **not** automatically update pinned DFCX `Environments`.
  - Therefore, every deployment pipeline MUST follow: **Backup -> Restore -> Re-apply Env Webhooks -> (Optional) Snapshot Flow Versions & Deploy to Environment -> Validate & Test -> Auto-Rollback on Failure**.

### Common Promotion Topologies
Choose or adapt the topology to match the user's setup before writing code:

| Topology | How It Works | Best For |
| :--- | :--- | :--- |
| **1. Single-Agent (Versions + Environments)** | One agent; CI snapshots Flow Versions and deploys them to `Test` / `Prod` DFCX Environments. | Small teams, low blast-radius requirements, rapid promotion. |
| **2. Multi-Agent Clones (`Dev -> Test -> Prod`)** | Separate DFCX agents (often separate GCP projects) restored from Git `JSON_PACKAGE` with per-env webhook overrides. | Strict IAM/project isolation between environments. |
| **3. Hybrid (Clones + Prod Flow Versions)** | Working/clone agents for `Dev` & `Test` (`DRAFT`), plus tracked immutable Flow Versions & Environments inside `Prod`. | Enterprise contact centers wanting both project isolation and instant Prod version rollback. |
| **4. Multi-Target Broadcast** | Change once in Git (`JSON_PACKAGE`) and roll out sequentially across all environments (e.g., `Dev + Test + Prod`) in one audited run. | Urgent static announcements, holiday hours, or outage banners — still preserving per-env webhooks, backups, and Prod Flow Versions. |

---

## 2. Discovery-First Agent Workflow

Before proposing changes or running commands, **inspect the current workspace**:

1. **Check what already exists:** Look for `CLAUDE.md`, `config/` (environment maps), `scripts/` (existing `dfcx-scrapi` CLIs), `agent/` (`JSON_PACKAGE` source), and CI workflows (`.github/workflows/`, `cloudbuild.yaml`, `.gitlab-ci.yml`).
   - **If automation already exists:** Follow the repository's existing CLI, config schema, and `CLAUDE.md` conventions — do not reinvent parallel scripts.
   - **If starting fresh (greenfield):** Ask the user for their target **topology** (from the table above), **CI/CD platform** (GitHub Actions, Cloud Build, GitLab CI, etc.), **GCP project(s)/region**, and **webhook/secret requirements** before scaffolding.
2. **Load deep references on demand:**
   - Read `references/scrapi-patterns.md` before writing or debugging Python `dfcx-scrapi` code (contains critical `dfcx-scrapi==2.0+` WIF auth, `pandas`, LRO polling, selective Flow Versioning, and Test Case patterns).
   - Read `references/ci-auth-and-iam.md` before configuring CI/CD authentication, Workload Identity Federation, IAM roles, or GitHub/Cloud Build variables.

---

## 3. Standard 6-Stage Build Automation Blueprint

Every production-grade Dialogflow CX CI/CD pipeline (regardless of CI runner) should implement these stages:

1. **Designer UI -> Git Sync:** Export `Dev` as `JSON_PACKAGE` via `Agents.export_agent(..., data_format="JSON_PACKAGE")`, poll LRO via `Operations.get_lro()`, unpack and pretty-print JSON deterministically, and open a Pull Request.
2. **PR Quality Gate (Shift-Left CI):**
   - Static hygiene lint on `JSON_PACKAGE` (valid JSON, HTTPS-only webhooks, no `localhost`, minimum training phrases per intent, Test Cases present).
   - Deploy PR candidate to a non-prod validation target (`DRAFT`), run `Agents.validate_agent()`, and execute native Test Cases via `TestCases.batch_run_test_cases()` (+ `calculate_coverage`). Block merge on any error or test failure.
3. **Pre-Prod / Test CD (On Merge to `main`):**
   - Take a timestamped `BLOB` backup to GCS -> restore `JSON_PACKAGE` -> substitute environment-specific webhook URLs (`Webhooks.update_webhook`) -> validate & run Test Cases -> auto-rollback on failure.
4. **Gated Production Promotion:**
   - Require human approval gate -> pre-deploy `BLOB` backup -> restore -> apply Prod webhook URLs -> create immutable Flow Versions (`Versions.create_version`, all flows or selective changed flows) -> deploy versions to the `Production` DFCX Environment (`Environments.deploy_flow_to_environment`) -> run Test Cases against the `Production` Environment -> auto-rollback on failure.
5. **Multi-Target Broadcast (Optional — Static Announcements):**
   - Edit once in Git -> static lint -> pre-deploy backups for non-dev targets -> sequential deploy across all target environments (preserving per-env webhooks, tracking Flow Versions in Prod, verifying tests on each) -> commit source change back to `main`.
6. **Rollback (Two Strategies):**
   - **Instant (Prod with Flow Versions):** `Environments.lookup_environment_history()` -> redeploy prior Flow Versions to the Environment.
   - **Full Agent Restore (Any Env):** `Agents.restore_agent()` from a timestamped GCS `BLOB` snapshot + re-apply env webhook overrides.

---

## 4. Non-Negotiable Safety Guardrails

1. **Never commit credentials or static SA keys:** Use keyless **Workload Identity Federation (OIDC)** or attached Cloud Build SAs. Store non-sensitive IDs in CI variables (`vars`); store real secrets (webhook tokens, API keys) in **Google Cloud Secret Manager**.
2. **Never skip lint or regression tests before promoting** to Test or Prod.
3. **Always take a pre-deploy GCS `BLOB` backup** before mutating Test or Prod.
4. **Always require explicit human confirmation** before executing any Production deployment, multi-environment broadcast, or rollback.
5. **Verify environment webhook URLs after every restore** so Dev/Test endpoints never leak into Prod (or vice versa).

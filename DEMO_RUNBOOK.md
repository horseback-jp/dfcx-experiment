# Live Customer Demo Runbook: Dialogflow CX CI/CD with `dfcx-scrapi` & Claude Code

**Estimated Runtime:** 15–18 minutes  
**Audience:** Contact Center Architects, Platform/DevOps Engineers, Conversation Design Leads  
**Core Message:** Dialogflow CX agents can follow the exact same GitOps discipline as microservices — **change once, deploy cleanly across `Dev → Test → Prod`** (tracking Flow Versions in Prod), support **1-shot broadcasts across all 3 environments** for static announcements, and be operated either from **GitHub Actions** or conversationally via **Claude Code (`/dfcx-cicd`)**.

---

## Pre-Demo Checklist (2 minutes before)

1. Open 3 browser tabs + 1 terminal:
   - **Tab 1:** Dialogflow CX Console (`dev`, `test`, and `prod` agents in `europe-west2`)
   - **Tab 2:** GitHub Repository → **Pull Requests** & **Actions** tabs
   - **Tab 3:** GCS Backup Bucket (`<project>-dfcx-cicd-backups`) showing `backups/` and `artifacts/`
   - **Terminal:** Local repo directory ready for **Claude Code** (`claude`) with `.env` populated
2. Verify `main` is clean and all 4 golden Test Cases pass in `test` and `prod`.

---

## Act 1: Designer UI → GitOps Pull Request (3 mins)

1. In **Dialogflow CX Console (Dev)**, add a new training phrase (e.g., `"Track my shipment please"`) to `order.status` and click **Save**.
2. In **GitHub → Actions → `Sync: Export Dev Agent -> Pull Request`**, click **Run workflow**.
3. Open the new PR → **Files changed**:
   - **Talk track:** *"Exporting as `JSON_PACKAGE` with deterministic formatting gives reviewers a clean 3-line JSON diff — never an opaque binary blob."*
4. Show **`CI: Validate & Test Dialogflow CX PR`** running static lint, live `validate_agent`, and all 4 native Test Cases with coverage.

---

## Act 2: Catching a Breaking Change Before Merge (3 mins)

1. On the PR branch, edit `agent/flows/Default Start Flow/pages/Order Status.json` so the fulfillment text diverges from `TC-01: Order Status Inquiry`, and commit.
2. Watch **`CI: Validate & Test Dialogflow CX PR`** fail automatically:
   - Open the **Job Summary**: `TC-01` shows **`❌ FAILED`** with the exact turn difference while `TC-02`–`TC-04` remain **`✅ PASSED`**.
   - **Talk track:** *"`dfcx-scrapi`'s `batch_run_test_cases()` caught the regression in seconds and blocked merge."*
3. Revert the breaking change so the PR returns to **4/4 PASSED**, then click **Merge pull request**.

---

## Act 3: Automated `Dev → Test` & Gated `Test → Prod` with Flow Versions (4 mins)

1. Merging to `main` automatically triggers **`CD: Deploy to Test`**:
   - Takes a pre-deploy GCS BLOB backup of `test`.
   - Restores `agent/` to the `test` clone agent and automatically swaps `order-lookup-webhook` to `https://test-api.example-retail.internal/v1/orders`.
   - Validates and runs all 4 Test Cases against `test`.
2. Now promote to Production: go to **Actions → `CD: Promote to Production`**, enter `release_tag: v1.1.0`, and click **Run workflow**.
   - Approve the **`production`** GitHub Environment gate live.
   - Show the **Prod** agent in Dialogflow CX Console:
     - **Manage → Webhooks**: URL is `https://api.example-retail.internal/v1/orders`.
     - **Manage → Versions & Environments**: New immutable Flow Versions (`v1.1.0`) deployed to the **`Production`** Environment, verified with **4/4 PASSED**.

---

## Act 4: Change-Once Broadcast Across All 3 Environments + 1-Click Rollback (3 mins)

**Story:** Sometimes you need to push a static announcement (holiday hours, outage notice) to **Dev, Test, and Prod at the same time** — without manual copy-paste across 3 consoles or breaking environment-specific webhooks.

1. Go to **Actions → `Ops: Broadcast Change to All 3 Envs (Dev + Test + Prod)`**:
   - `announcement_text`: `"Hello! Please note our support lines close at 4pm Friday for a bank holiday. How can I help you today?"`
   - `version_tag`: `ann-bank-holiday`
   - Click **Run workflow** (and approve the `production` gate).
2. Show the unified **Broadcast Deployment Summary** table:
   - Single edit committed back to `main` (Git stays single source of truth).
   - Pre-deploy backups saved for `test` and `prod`.
   - Deployed cleanly to **Dev**, **Test**, and **Prod** — each keeping its own webhook URL, with a selective Flow Version (`Default Start Flow` only) tracked in **Prod** and all 4 tests passing!
3. Demonstrate **1-Click Rollback** via **`Ops: Rollback Dialogflow CX Environment`** (`environment: prod`, `mode: previous-version`) — instantly reverts the `Production` Environment to the prior Flow Version and re-verifies 4/4 tests.

---

## Act 5: Driving CI/CD Conversationally with Claude Code (`/dfcx-cicd`) (4 mins)

**Story:** Everything we just did in GitHub Actions is also packaged as an open **Agent Skill** (`.claude/skills/dfcx-cicd/SKILL.md`), so engineers using **Claude Code** (or any compatible coding agent) can operate the exact same guardrailed workflow in plain English.

1. Open your terminal in the repo root and launch **`claude`**.
2. Type one of the prompts from [`.claude/skills/dfcx-cicd/references/demo-prompts.md`](.claude/skills/dfcx-cicd/references/demo-prompts.md), e.g.:
   > *"Using `/dfcx-cicd`, update our static welcome announcement to mention our 4pm Friday holiday closing, show me the JSON diff, and broadcast it across Dev, Test, and Prod (tagging the Prod Flow Version `ann-holiday-live`)."*
3. Highlight the **built-in skill guardrails**:
   - Claude Code edits the single source of truth in `agent/`, shows the exact `git diff`, runs `lint`, and **pauses for explicit human approval** before executing `deploy-all` against Production.
   - Once approved, it invokes `scripts/dfcx_cicd.py deploy-all` — running the exact same backups, env-specific webhook swaps, Prod Flow Versioning, and regression tests as GitHub Actions.

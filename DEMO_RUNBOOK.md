# Live Customer Demo Runbook: Dialogflow CX CI/CD with `dfcx-scrapi`

**Estimated Runtime:** 12–15 minutes  
**Audience:** Contact Center Architects, Platform/DevOps Engineers, Conversation Design Leads  
**Core Message:** Dialogflow CX agents can follow the exact same GitOps discipline as application microservices — readable PR diffs, automated regression gates, environment-aware deployments, immutable Flow Versions, and instant rollback — powered by Google's open-source `dfcx-scrapi` library.

---

## Pre-Demo Checklist (2 minutes before)

1. Open 3 browser tabs:
   - **Tab 1:** Dialogflow CX Console (`dfcx-cicd-demo-dev` and `dfcx-cicd-demo-staging` in `europe-west2`)
   - **Tab 2:** GitHub Repository -> **Pull Requests** & **Actions** tabs
   - **Tab 3:** GCS Backup Bucket (`<project>-dfcx-cicd-backups`) showing `backups/` and `artifacts/`
2. Verify `main` is clean and all 4 golden Test Cases pass in `staging`.

---

## Act 1: Designer UI -> GitOps Pull Request (3 mins)

**Story:** Conversation designers love the Dialogflow CX visual canvas; engineers want code review and audit trails in Git. With `dfcx-scrapi`, both teams share one workflow.

1. In **Dialogflow CX Console (`dfcx-cicd-demo-dev`)**, make a visible change:
   - Open **Default Start Flow -> Order Status** page and add a friendly tweak to the fulfillment message, OR add a new training phrase (e.g., `"Track my shipment please"`) to intent `order.status`.
   - Click **Save**.
2. Switch to **GitHub -> Actions -> `Sync: Export Dev Agent -> Pull Request`** and click **Run workflow**.
3. Open the newly created Pull Request and click **Files changed**:
   - **Talk track:** *"Because we export using Dialogflow CX's `JSON_PACKAGE` format and format deterministically, the reviewer sees a clean 3-line JSON diff — not an opaque binary blob."*
4. Point out that **`CI: Validate & Test Dialogflow CX PR`** automatically kicked off and posted:
   - Static hygiene check (valid JSON, HTTPS-only webhooks, training phrase thresholds)
   - Live DFCX `validate_agent` check
   - Native Test Case execution table + Intent/Transition coverage in the Job Summary.

---

## Act 2: Catching a Breaking Change Before Merge (3 mins)

**Story:** What happens when a well-meaning change accidentally breaks an existing customer journey?

1. On the open PR branch (either in GitHub's web editor or locally), edit `agent/flows/Default Start Flow/pages/Order Status.json` and change the response text to something that diverges from `TC-01: Order Status Inquiry` (or remove the `order.status` transition route in `Default Start Flow.json`).
2. Commit and push to the PR branch.
3. Watch **`CI: Validate & Test Dialogflow CX PR`** fail automatically:
   - Open the GitHub Actions **Job Summary**: `TC-01: Order Status Inquiry` shows **`❌ FAILED`** with the exact turn difference, while `TC-02`, `TC-03`, and `TC-04` remain **`✅ PASSED`**.
   - **Talk track:** *"Zero manual clicking in the simulator — `dfcx-scrapi`'s `TestCases.batch_run_test_cases()` caught the regression in seconds and blocked the PR from merging."*

---

## Act 3: Fix, Merge & Automated Staging Promotion (4 mins)

**Story:** Fix the regression (or update the golden test case alongside the intentional copy change) and watch Continuous Delivery take over.

1. Revert the breaking edit (or update `agent/testCases/TC-01...json` to match the intentional new copy) and push.
2. Once the PR check turns green (**4/4 PASSED**), click **Merge pull request**.
3. Open **GitHub -> Actions -> `CD: Deploy to Staging`** and highlight the 4 automated steps:
   1. **Pre-Deploy Backup**: Exports a timestamped `BLOB` snapshot of Staging to GCS.
   2. **Deploy & Webhook Swap**: Restores the `JSON_PACKAGE` to `dfcx-cicd-demo-staging`, then automatically rewrites `order-lookup-webhook` from the Dev URL (`dev-api...`) to the Staging URL (`staging-api...`).
   3. **Immutable Flow Versions + Environment**: Creates a new Flow Version (`stg-<sha>`) for both `Default Start Flow` and `Returns Flow`, and deploys them into the **`Staging`** DFCX Environment.
   4. **Post-Deploy Verification**: Runs all Test Cases directly against the **`Staging` Environment** (not just Draft).
4. Briefly show the **Staging** agent in the DFCX Console:
   - Open **Manage -> Webhooks -> `order-lookup-webhook`** to prove the URL is now `https://staging-api.example-retail.internal/v1/orders`.
   - Open **Manage -> Environments -> Staging** to show the newly deployed Flow Versions.

---

## Act 4: Gated Production Promotion & 1-Click Rollback (3 mins)

**Story:** Production releases need human sign-off and an instant escape hatch.

1. Go to **GitHub -> Actions -> `CD: Promote to Production`**, enter `release_tag: v1.0.0`, and click **Run workflow**.
   - *(If the `production` GitHub Environment has Required Reviewers enabled, approve the deployment gate live!)*
2. Show the green Production summary: Pre-promote GCS backup saved, Prod webhook URL applied (`https://api.example-retail.internal/v1/orders`), Flow Versions `v1.0.0` deployed to the **`Production`** Environment, and smoke tests passing.
3. Finally, demonstrate **1-Click Rollback**:
   - Go to **GitHub -> Actions -> `Ops: Rollback Dialogflow CX Environment`**.
   - Choose `environment: staging` and `mode: previous-version` (reverts instantly via `Environments.lookup_environment_history`) OR `mode: gcs-snapshot` with any URI from the GCS `backups/` folder.
   - Show the post-rollback automated test pass proving the environment is healthy again.

---

## Common Customer Q&A

- **Why `JSON_PACKAGE` instead of `BLOB` in Git?**  
  `BLOB` is an opaque binary archive — impossible to code-review in a PR. `JSON_PACKAGE` gives clean diffs per intent, flow, page, webhook, and test case. We still use `BLOB` for fast, atomic GCS backup snapshots.
- **How do you handle secrets or per-environment webhook endpoints?**  
  `config/environments.yaml` maps webhook display names to environment-specific URLs (and can be extended to inject headers from Secret Manager during `deploy`), so environment URLs never leak across Dev/Staging/Prod.
- **Can we run this on Cloud Build, GitLab CI, or Jenkins instead of GitHub Actions?**  
  Yes — 100% of the logic lives in `scripts/dfcx_cicd.py` using `dfcx-scrapi`. The workflow YAMLs are thin wrappers that can be dropped into any CI runner.

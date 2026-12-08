# Natural-Language Demo Prompts (`/dfcx-cicd`)

Copy-paste these prompts into **Claude Code** (or any Agent Skills-compatible coding agent) to demonstrate both **greenfield CI/CD scaffolding** and **day-to-day Dialogflow CX operations**.

---

## Mode 1: Greenfield — Setting Up CI/CD in a Customer's Own Repo

> Using `/dfcx-cicd`, help me design and scaffold Dialogflow CX CI/CD automation for our team. We have a Dev agent, a Test clone agent, and a Prod agent where we track Flow Versions. We use GitHub Actions with Workload Identity Federation and need a PR regression gate plus a way to broadcast static announcements to all 3 environments at once.

---

## Mode 2: Operating an Existing Repo (`Dev -> Test -> Prod`)

1. **Pull & review Designer changes from Dev:**
   > Using `/dfcx-cicd`, export the latest changes from our Dev Dialogflow CX agent into `agent/`, summarize what changed in the JSON diff, and run lint + regression tests against Dev.

2. **Promote to Test:**
   > Back up Test, deploy `agent/` to Test, confirm the Test webhook URL was applied, and run all Dialogflow CX Test Cases against Test.

3. **Promote to Production with Flow Versioning:**
   > Promote this release to Prod with version tag `v1.1.0`, creating a new Flow Version in Prod and verifying the Production Environment with our test suite. Show me the plan before executing.

---

## Mode 3: Change-Once Broadcast Across All 3 Environments (Static Announcement)

> Using `/dfcx-cicd`, update our static welcome announcement to:
> *"Hello! Please note our phone lines will close at 4pm this Friday for a bank holiday. How can I help you today?"*
>
> Show me the exact JSON diff first, then broadcast the change across **Dev, Test, and Prod** in one shot (tagging the Prod Flow Version `ann-bank-holiday`), keeping each environment's own webhook URLs intact and running regression tests on all three.

---

## Mode 4: Instant Production Rollback

> Roll Production back to the previous Flow Version using `/dfcx-cicd` and re-run the Production Environment tests to verify recovery.

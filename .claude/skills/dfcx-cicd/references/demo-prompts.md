# Live Claude Code Demo Prompts (`/dfcx-cicd`)

Copy-paste these natural-language prompts into **Claude Code** (or any Agent Skills-compatible coding agent) inside this repository to demonstrate AI-assisted Dialogflow CX CI/CD live.

---

## Scenario A: Standard Feature Promotion (`Dev -> Test -> Prod`)

1. **Pull & review Designer changes from Dev:**
   > Using `/dfcx-cicd`, export the latest changes from our Dev Dialogflow CX agent into `agent/`, show me a plain-English summary of what changed in the JSON diff, and run lint + regression tests against Dev.

2. **Promote to Test:**
   > Everything looks good. Back up Test, deploy `agent/` to Test, confirm the Test webhook URL was applied, and run all Dialogflow CX Test Cases against Test.

3. **Promote to Production with Flow Versioning:**
   > Promote this release to Prod with version tag `v1.1.0`, creating a new Flow Version in Prod and verifying the Production Environment with our test suite. Show me the plan before executing.

---

## Scenario B: Change-Once Broadcast Across All 3 Environments (Static Announcement)

> Using `/dfcx-cicd`, update our static welcome announcement to:
> *"Hello! Please note our phone lines will close at 4pm this Friday for a bank holiday. How can I help you today?"*
>
> Show me the exact JSON diff first, then broadcast the change across **Dev, Test, and Prod** in one shot (tagging the Prod Flow Version `ann-bank-holiday`), keeping each environment's own webhook URLs intact and running regression tests on all three.

---

## Scenario C: Catching a Breaking Change Before It Ships

> Edit the `Order Status` page response in `agent/flows/Default Start Flow/pages/Order Status.json` to say `"Order tracking is temporarily offline."`, then deploy to Dev and run the regression test suite so we can see how CI catches the mismatch.

*(After showing the `TC-01` failure, follow up with:)*
> Revert that change to `Order Status.json` and re-run the tests to confirm we're back to 4/4 green.

---

## Scenario D: Instant 1-Click Production Rollback

> Roll Production back to the previous Flow Version using `/dfcx-cicd` and re-run the Production Environment tests to verify recovery.

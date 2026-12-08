# CLAUDE.md — Dialogflow CX CI/CD Demo Repository

This repository is a live reference implementation of GitOps CI/CD for **Google Cloud Dialogflow CX** (classic Dialogflow CX via `dfcx-scrapi`, **not** CX Agent Studio).

## Portable Skill
This repo bundles the generic, repo-agnostic **`/dfcx-cicd`** skill at `.claude/skills/dfcx-cicd/SKILL.md` (with deep references in `.claude/skills/dfcx-cicd/references/`). Customers can copy `.claude/skills/dfcx-cicd/` into any repository.

## This Repository's Layout & Commands
When operating inside **this** repo, use the pre-built CLI and config rather than writing new scripts:

- **CLI:** `.venv/bin/python scripts/dfcx_cicd.py` (always load `.env` first: `set -a; [ -f .env ] && source .env; set +a`)
- **Config:** `config/environments.yaml` — defines:
  - `dev` (`DRAFT`, `dev-api...` webhook)
  - `test` (`DRAFT`, `test-api...` webhook; falls back to `DFCX_STAGING_AGENT_ID` if `DFCX_TEST_AGENT_ID` is unset)
  - `prod` (`track_flow_versions: true`, `Production` Environment, `api...` webhook)
- **Source of Truth:** `agent/` (`JSON_PACKAGE` exported from Dev)
- **Common Subcommands:**
  - `export --env dev --out agent`
  - `lint --source agent [--env dev|test|prod]`
  - `test --env dev|test|prod [--use-environment]`
  - `backup --env test|prod --tag <label>`
  - `deploy --env test|prod --source agent [--version-tag <tag>] [--flows "Default Start Flow"]`
  - `update-announcement --source agent --text "<msg>"`
  - `deploy-all --source agent --version-tag <tag> [--flows "Default Start Flow"]`
  - `rollback --env test|prod (--previous-version | --gcs-uri gs://...)`
  - `list-backups --env test|prod`

## Repo Guardrails
- Never commit `.env`, GCP project IDs, or credentials (public repository).
- Always run `lint` and `test` before promoting, back up before mutating `test` or `prod`, and ask for explicit human confirmation before `prod` deploys, `deploy-all` broadcasts, or `rollback`.

# CLAUDE.md — Dialogflow CX CI/CD (`dfcx-scrapi`)

This repository demonstrates GitOps CI/CD for **Google Cloud Dialogflow CX** agents (classic Dialogflow CX via `dfcx-scrapi`, **not** CX Agent Studio).

## Topology
- **`dev`**: Authoring agent (`DRAFT`)
- **`test`**: Pre-production clone agent (`DRAFT` + Test webhook URLs + automated Test Cases)
- **`prod`**: Production agent with **tracked Flow Versions** deployed to the `Production` DFCX Environment
- **Change-Once Broadcast (`deploy-all`)**: Updates static announcements once in `agent/` and rolls out across `dev`, `test`, and `prod` with pre-deploy backups, env-safe webhook URL preservation, Prod Flow Versioning, and regression testing.

## Project Skill
Use the bundled **`/dfcx-cicd`** skill (`.claude/skills/dfcx-cicd/SKILL.md`) for all Dialogflow CX export, lint, test, deploy, broadcast, and rollback tasks.

## Quick Rules
- Always source `.env` (gitignored) and use `.venv/bin/python` when running `scripts/dfcx_cicd.py`.
- Never commit `.env`, project IDs, or credentials to Git.
- Never promote to `prod` or run `deploy-all` without explicit human confirmation and passing `lint` + `test` checks.

#!/usr/bin/env python3
"""Dialogflow CX CI/CD CLI powered by dfcx-scrapi.

Supports the complete GitOps lifecycle for Dialogflow CX agents:
  - export       : Export a DFCX agent as a human-readable JSON_PACKAGE into Git
  - backup       : Create a timestamped BLOB backup snapshot in GCS
  - lint         : Static JSON/hygiene checks + optional live DFCX validate_agent
  - deploy       : Restore JSON_PACKAGE, swap env webhook URLs, snapshot Flow Versions & update Environment
  - test         : Run native DFCX Test Cases (batch_run_test_cases) + coverage report
  - rollback     : Roll back via GCS BLOB snapshot or previous DFCX Environment history
  - list-backups : List recent GCS backup snapshots for an environment
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import google.auth
import yaml
from dfcx_scrapi.core.agents import Agents
from dfcx_scrapi.core.environments import Environments
from dfcx_scrapi.core.flows import Flows
from dfcx_scrapi.core.operations import Operations
from dfcx_scrapi.core.test_cases import TestCases
from dfcx_scrapi.core.versions import Versions
from dfcx_scrapi.core.webhooks import Webhooks
from google.cloud import storage

ENV_VAR_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}")
CLOUD_PLATFORM_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]


def get_credentials() -> Any:
    """Load ADC with explicit cloud-platform scope for Workload Identity Federation.

    dfcx-scrapi's default ScrapiBase() calls google.auth.default() without scopes
    and refreshes immediately, which fails on WIF external_account credentials.
    Passing pre-scoped credentials works identically on WIF, Service Accounts,
    and local user ADC.
    """
    creds, _ = google.auth.default(scopes=CLOUD_PLATFORM_SCOPES)
    return creds


# ---------------------------------------------------------------------------
# Configuration & helpers
# ---------------------------------------------------------------------------

def _expand_env_vars(value: Any) -> Any:
    if isinstance(value, str):
        def _repl(match: re.Match[str]) -> str:
            var_name, default = match.group(1), match.group(2)
            env_val = os.environ.get(var_name)
            if env_val is not None and env_val != "":
                return env_val
            if default is not None:
                return default
            return match.group(0)
        return ENV_VAR_PATTERN.sub(_repl, value)
    if isinstance(value, dict):
        return {k: _expand_env_vars(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_env_vars(v) for v in value]
    return value


def load_config(config_path: str) -> Dict[str, Any]:
    with open(config_path, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    return _expand_env_vars(raw)


def resolve_env(cfg: Dict[str, Any], env_name: str) -> Dict[str, Any]:
    envs = cfg.get("environments", {})
    if env_name not in envs:
        raise ValueError(f"Unknown environment '{env_name}'. Expected one of: {list(envs.keys())}")
    env_cfg = dict(envs[env_name])
    agent_id = env_cfg.get("agent_id", "")
    if not agent_id or "${" in agent_id:
        raise ValueError(
            f"Agent ID for '{env_name}' is not configured ({agent_id!r}). "
            f"Set DFCX_{env_name.upper()}_AGENT_ID in your environment or .env file."
        )
    env_cfg["project_id"] = cfg.get("project_id") or agent_id.split("/")[1]
    env_cfg["location"] = cfg.get("location") or agent_id.split("/")[3]
    env_cfg["backup_bucket"] = cfg.get("backup_bucket", "")
    return env_cfg


def parse_gcs_uri(gcs_uri: str) -> Tuple[str, str]:
    if not gcs_uri.startswith("gs://"):
        raise ValueError(f"Invalid GCS URI: {gcs_uri}")
    without_scheme = gcs_uri[5:]
    bucket_name, _, blob_name = without_scheme.partition("/")
    if not bucket_name or not blob_name:
        raise ValueError(f"GCS URI must include bucket and object path: {gcs_uri}")
    return bucket_name, blob_name


def wait_for_lro(ops: Operations, lro_name: str, timeout_sec: int = 300, poll_sec: float = 3.0) -> Any:
    """Poll a Dialogflow CX Long-Running Operation until completion."""
    deadline = time.time() + timeout_sec
    while True:
        op = ops.get_lro(lro_name)
        if op.done:
            if op.error and op.error.code != 0:
                raise RuntimeError(f"Dialogflow CX LRO failed ({op.error.code}): {op.error.message}")
            return op
        if time.time() >= deadline:
            raise TimeoutError(f"Timed out after {timeout_sec}s waiting for LRO: {lro_name}")
        time.sleep(poll_sec)


def append_github_summary(markdown: str) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(markdown.rstrip() + "\n\n")


def set_github_output(key: str, value: str) -> None:
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as fh:
            fh.write(f"{key}={value}\n")


def _timestamp() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%SZ")


def _format_json_tree(root: Path) -> int:
    """Pretty-print all JSON files deterministically for clean Git diffs."""
    count = 0
    for path in sorted(root.rglob("*.json")):
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True, ensure_ascii=False)
            fh.write("\n")
        count += 1
    return count


def _zip_directory(source_dir: Path, zip_path: Path) -> None:
    """Create a deterministic ZIP archive of a JSON_PACKAGE agent directory."""
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(source_dir.rglob("*")):
            if file_path.is_file():
                arcname = file_path.relative_to(source_dir).as_posix()
                zf.write(file_path, arcname=arcname)


def _apply_webhook_overrides(agent_id: str, webhook_overrides: Dict[str, str], creds: Any = None) -> int:
    """Substitute environment-specific webhook URIs after agent restore."""
    if not webhook_overrides:
        print("No webhook URL overrides configured for this environment.")
        return 0

    wh_client = Webhooks(creds=creds or get_credentials())
    existing = wh_client.list_webhooks(agent_id=agent_id) or []
    updated = 0
    for wh in existing:
        if wh.display_name in webhook_overrides:
            target_uri = webhook_overrides[wh.display_name]
            old_uri = getattr(wh.generic_web_service, "uri", "")
            if old_uri == target_uri:
                print(f"  Webhook '{wh.display_name}' already points to {target_uri}")
                continue
            wh.generic_web_service.uri = target_uri
            wh_client.update_webhook(webhook_id=wh.name, webhook_obj=wh)
            print(f"  Webhook '{wh.display_name}': {old_uri} -> {target_uri}")
            updated += 1
    return updated


# ---------------------------------------------------------------------------
# Subcommand: export (JSON_PACKAGE -> Git working tree)
# ---------------------------------------------------------------------------

def cmd_export(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    env_cfg = resolve_env(cfg, args.env)
    bucket_name = env_cfg["backup_bucket"]
    if not bucket_name or "${" in bucket_name:
        raise ValueError("DFCX_BACKUP_BUCKET must be set to export JSON_PACKAGE via GCS.")

    agent_id = env_cfg["agent_id"]
    out_dir = Path(args.out)
    tmp_blob_path = f"tmp/exports/{args.env}-{_timestamp()}.zip"
    gcs_uri = f"gs://{bucket_name}/{tmp_blob_path}"

    print(f"[export] Exporting '{args.env}' agent ({agent_id}) as JSON_PACKAGE to {gcs_uri}...")
    creds = get_credentials()
    agents = Agents(creds=creds)
    ops = Operations(creds=creds)
    lro_name = agents.export_agent(
        agent_id=agent_id,
        gcs_bucket_uri=gcs_uri,
        data_format="JSON_PACKAGE",
    )
    wait_for_lro(ops, lro_name)

    gcs_client = storage.Client(project=env_cfg["project_id"], credentials=creds)
    bucket = gcs_client.bucket(bucket_name)
    blob = bucket.blob(tmp_blob_path)

    with tempfile.TemporaryDirectory() as tmpdir:
        local_zip = Path(tmpdir) / "agent.zip"
        blob.download_to_filename(str(local_zip))

        if out_dir.exists():
            shutil.rmtree(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(local_zip, "r") as zf:
            zf.extractall(out_dir)

    formatted = _format_json_tree(out_dir)
    if not args.keep_gcs_temp:
        blob.delete()

    print(f"[export] Unpacked and formatted {formatted} JSON files into {out_dir}/")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: backup (BLOB snapshot -> GCS)
# ---------------------------------------------------------------------------

def cmd_backup(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    env_cfg = resolve_env(cfg, args.env)
    bucket_name = env_cfg["backup_bucket"]
    if not bucket_name or "${" in bucket_name:
        raise ValueError("DFCX_BACKUP_BUCKET must be set to create backups.")

    agent_id = env_cfg["agent_id"]
    tag = re.sub(r"[^a-zA-Z0-9._-]+", "-", args.tag)
    blob_path = f"backups/{args.env}/{_timestamp()}-{tag}.blob"
    gcs_uri = f"gs://{bucket_name}/{blob_path}"

    print(f"[backup] Creating BLOB snapshot of '{args.env}' ({agent_id}) -> {gcs_uri}...")
    creds = get_credentials()
    agents = Agents(creds=creds)
    ops = Operations(creds=creds)
    lro_name = agents.export_agent(
        agent_id=agent_id,
        gcs_bucket_uri=gcs_uri,
        data_format="BLOB",
    )
    wait_for_lro(ops, lro_name)

    print(f"[backup] Snapshot saved: {gcs_uri}")
    set_github_output("backup_uri", gcs_uri)
    append_github_summary(f"### Backup Snapshot (`{args.env}`)\n- **GCS URI:** `{gcs_uri}`")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: lint (Static JSON hygiene + optional live validate_agent)
# ---------------------------------------------------------------------------

def cmd_lint(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    lint_cfg = cfg.get("lint", {})
    min_phrases = int(lint_cfg.get("min_training_phrases", 3))
    require_tests = bool(lint_cfg.get("require_test_cases", True))
    disallow_http = bool(lint_cfg.get("disallow_http_webhooks", True))

    source_dir = Path(args.source)
    errors: List[str] = []
    warnings: List[str] = []

    if not source_dir.exists():
        errors.append(f"Source directory '{source_dir}' does not exist.")
    else:
        agent_json = source_dir / "agent.json"
        if not agent_json.exists():
            errors.append(f"Missing required '{agent_json}'.")

        # 1. Validate all JSON files parse cleanly
        json_files = sorted(source_dir.rglob("*.json"))
        for jf in json_files:
            try:
                with open(jf, "r", encoding="utf-8") as fh:
                    json.load(fh)
            except json.JSONDecodeError as exc:
                errors.append(f"Invalid JSON in {jf}: {exc}")

        # 2. Check webhook URLs
        webhooks_dir = source_dir / "webhooks"
        if webhooks_dir.exists():
            for wh_file in sorted(webhooks_dir.glob("*.json")):
                data = json.loads(wh_file.read_text(encoding="utf-8"))
                uri = data.get("genericWebService", {}).get("uri", "")
                if disallow_http and uri.startswith("http://"):
                    errors.append(f"Webhook '{wh_file.stem}' uses insecure HTTP URL: {uri}")
                if "localhost" in uri or "127.0.0.1" in uri:
                    errors.append(f"Webhook '{wh_file.stem}' points to localhost: {uri}")

        # 3. Check custom intents have sufficient training phrases
        intents_dir = source_dir / "intents"
        if intents_dir.exists():
            for intent_dir in sorted(p for p in intents_dir.iterdir() if p.is_dir()):
                if intent_dir.name in ("Default Negative Intent", "Default Welcome Intent"):
                    continue
                tp_dir = intent_dir / "trainingPhrases"
                tp_files = list(tp_dir.glob("*.json")) if tp_dir.exists() else []
                phrase_count = 0
                for tpf in tp_files:
                    tp_data = json.loads(tpf.read_text(encoding="utf-8"))
                    phrase_count += len(tp_data.get("trainingPhrases", []))
                if phrase_count < min_phrases:
                    warnings.append(
                        f"Intent '{intent_dir.name}' has {phrase_count} training phrase(s) "
                        f"(recommended >= {min_phrases})."
                    )

        # 4. Check Test Cases exist
        tc_dir = source_dir / "testCases"
        tc_files = list(tc_dir.glob("*.json")) if tc_dir.exists() else []
        if require_tests and not tc_files:
            errors.append("No Dialogflow CX Test Cases found under agent/testCases/.")

    # 5. Optional live DFCX validate_agent check
    live_rows: List[str] = []
    if args.env:
        env_cfg = resolve_env(cfg, args.env)
        agent_id = env_cfg["agent_id"]
        print(f"[lint] Running live Dialogflow CX validate_agent on '{args.env}' ({agent_id})...")
        agents = Agents(creds=get_credentials())
        val_result = agents.validate_agent(agent_id=agent_id)
        for flow_res in val_result.get("flow_validation_results", []):
            flow_name = flow_res.get("name", "unknown")
            for msg in flow_res.get("validation_messages", []):
                severity = str(msg.get("severity", "INFO"))
                detail = msg.get("detail", "")
                res_type = str(msg.get("resource_type", ""))
                live_rows.append(f"| `{severity}` | `{res_type}` | {detail} |")
                if "ERROR" in severity.upper():
                    errors.append(f"[DFCX validate_agent] ({flow_name}) {detail}")
                elif "WARNING" in severity.upper():
                    warnings.append(f"[DFCX validate_agent] ({flow_name}) {detail}")

    # Render summary
    lines = ["### Dialogflow CX Lint & Validation Report", ""]
    lines.append(f"- **Errors:** {len(errors)}")
    lines.append(f"- **Warnings:** {len(warnings)}")
    if errors:
        lines.append("\n#### Errors")
        lines.extend(f"- ❌ {e}" for e in errors)
    if warnings:
        lines.append("\n#### Warnings")
        lines.extend(f"- ⚠️ {w}" for w in warnings)
    if live_rows:
        lines.append("\n#### Live DFCX Validation Messages")
        lines.append("| Severity | Resource Type | Detail |")
        lines.append("| :--- | :--- | :--- |")
        lines.extend(live_rows)
    if not errors and not warnings:
        lines.append("\n✅ All static hygiene checks and validations passed with zero issues.")

    report = "\n".join(lines)
    print(report)
    append_github_summary(report)
    return 1 if errors else 0


# ---------------------------------------------------------------------------
# Subcommand: deploy (Restore JSON_PACKAGE + webhooks + Flow Versions + Env)
# ---------------------------------------------------------------------------

def cmd_deploy(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    env_cfg = resolve_env(cfg, args.env)
    bucket_name = env_cfg["backup_bucket"]
    if not bucket_name or "${" in bucket_name:
        raise ValueError("DFCX_BACKUP_BUCKET must be set to stage deployment artifacts.")

    agent_id = env_cfg["agent_id"]
    source_dir = Path(args.source)
    if not (source_dir / "agent.json").exists():
        raise FileNotFoundError(f"Expected JSON_PACKAGE with agent.json in '{source_dir}'.")

    version_tag = args.version_tag or f"{args.env}-{_timestamp()}"
    safe_tag = re.sub(r"[^a-zA-Z0-9._-]+", "-", version_tag)
    artifact_blob_path = f"artifacts/{args.env}/{_timestamp()}-{safe_tag}.zip"
    gcs_uri = f"gs://{bucket_name}/{artifact_blob_path}"

    print(f"[deploy] Packaging '{source_dir}' and uploading to {gcs_uri}...")
    creds = get_credentials()
    gcs_client = storage.Client(project=env_cfg["project_id"], credentials=creds)
    bucket = gcs_client.bucket(bucket_name)
    with tempfile.TemporaryDirectory() as tmpdir:
        local_zip = Path(tmpdir) / "agent.zip"
        _zip_directory(source_dir, local_zip)
        bucket.blob(artifact_blob_path).upload_from_filename(str(local_zip))

    print(f"[deploy] Restoring '{args.env}' agent ({agent_id}) from {gcs_uri}...")
    agents = Agents(creds=creds)
    ops = Operations(creds=creds)
    lro_name = agents.restore_agent(agent_id=agent_id, gcs_bucket_uri=gcs_uri)
    wait_for_lro(ops, lro_name)
    print("[deploy] Agent restore complete.")

    print(f"[deploy] Applying environment-specific webhook URLs for '{args.env}'...")
    _apply_webhook_overrides(agent_id, env_cfg.get("webhooks", {}), creds=creds)

    deployed_versions: List[Tuple[str, str]] = []
    if not args.skip_versioning:
        print(f"[deploy] Creating Flow Versions tagged '{version_tag}'...")
        flows_client = Flows(creds=creds)
        versions_client = Versions(creds=creds)
        envs_client = Environments(creds=creds)

        all_flows = flows_client.list_flows(agent_id=agent_id) or []
        for flow in all_flows:
            desc = f"Automated CI/CD deployment ({version_tag}) at {_timestamp()}"
            lro = versions_client.create_version(
                flow_id=flow.name,
                display_name=version_tag[:64],
                description=desc,
            )
            ver = lro.result(timeout=300)
            print(f"  Created version for flow '{flow.display_name}': {ver.name}")
            deployed_versions.append((flow.display_name, ver.name))

        dfcx_env_name = env_cfg.get("dfcx_environment_name")
        if dfcx_env_name and deployed_versions:
            env_map = envs_client.get_environments_map(agent_id=agent_id, reverse=True) or {}
            env_resource = env_map.get(dfcx_env_name)
            if not env_resource:
                print(f"[deploy] Creating DFCX Environment '{dfcx_env_name}'...")
                version_configs = [(ver_name, None) for _, ver_name in deployed_versions]
                # Use proto directly for crisp creation across all flows
                from google.cloud.dialogflowcx_v3beta1 import types as cx_types
                env_proto = cx_types.Environment(
                    display_name=dfcx_env_name,
                    description=f"Managed by CI/CD ({version_tag})",
                    version_configs=[
                        cx_types.Environment.VersionConfig(version=ver_name)
                        for _, ver_name in deployed_versions
                    ],
                )
                lro = envs_client.create_environment(environment=env_proto, agent_id=agent_id)
                created_env = lro.result(timeout=300)
                print(f"  Created Environment '{dfcx_env_name}': {created_env.name}")
            else:
                print(f"[deploy] Deploying Flow Versions to DFCX Environment '{dfcx_env_name}'...")
                for flow_name, ver_name in deployed_versions:
                    lro = envs_client.deploy_flow_to_environment(
                        environment_id=env_resource,
                        flow_version=ver_name,
                    )
                    lro.result(timeout=300)
                    print(f"  Deployed '{flow_name}' -> {ver_name.split('/')[-1]}")

    summary_lines = [
        f"### Deployment Summary (`{args.env}`)",
        f"- **Artifact URI:** `{gcs_uri}`",
        f"- **Version Tag:** `{version_tag}`",
        f"- **Flows Versioned:** {len(deployed_versions)}",
    ]
    append_github_summary("\n".join(summary_lines))
    set_github_output("artifact_uri", gcs_uri)
    set_github_output("version_tag", version_tag)
    return 0


# ---------------------------------------------------------------------------
# Subcommand: test (Batch run native DFCX Test Cases + Coverage)
# ---------------------------------------------------------------------------

def cmd_test(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    env_cfg = resolve_env(cfg, args.env)
    agent_id = env_cfg["agent_id"]

    creds = get_credentials()
    tc_client = TestCases(creds=creds)
    all_tcs = tc_client.list_test_cases(agent_id=agent_id) or []

    if args.tags:
        wanted = set(args.tags)
        all_tcs = [tc for tc in all_tcs if wanted.intersection(set(tc.tags or []))]

    if not all_tcs:
        msg = f"❌ No Dialogflow CX Test Cases found in '{args.env}' (filter={args.tags or 'all'})."
        print(msg)
        append_github_summary(msg)
        return 1

    env_resource = None
    target_label = "DRAFT"
    if args.use_environment:
        dfcx_env_name = env_cfg.get("dfcx_environment_name")
        envs_client = Environments(creds=creds)
        env_map = envs_client.get_environments_map(agent_id=agent_id, reverse=True) or {}
        env_resource = env_map.get(dfcx_env_name)
        if not env_resource:
            raise ValueError(
                f"DFCX Environment '{dfcx_env_name}' not found on '{args.env}' agent. "
                "Deploy with versioning enabled first or omit --use-environment."
            )
        target_label = f"Environment: {dfcx_env_name}"

    tc_by_id = {tc.name: tc for tc in all_tcs}
    tc_names = list(tc_by_id.keys())

    print(f"[test] Running {len(tc_names)} Dialogflow CX Test Case(s) on '{args.env}' ({target_label})...")
    batch_response = tc_client.batch_run_test_cases(
        test_cases=tc_names,
        agent_id=agent_id,
        environment=env_resource,
    )

    passed = 0
    failed = 0
    rows: List[str] = []
    json_records: List[Dict[str, Any]] = []

    for res in batch_response.results:
        # Result name: projects/.../testCases/<tc_id>/results/<res_id>
        tc_id = res.name.rsplit("/results/", 1)[0]
        tc_obj = tc_by_id.get(tc_id)
        display_name = tc_obj.display_name if tc_obj else tc_id.split("/")[-1]
        tags = ", ".join(tc_obj.tags) if (tc_obj and tc_obj.tags) else "-"
        status_name = getattr(res.test_result, "name", str(res.test_result))
        is_pass = status_name == "PASSED" or str(res.test_result) == "TestResult.PASSED" or res.test_result == 1

        diff_notes = ""
        if not is_pass:
            failed += 1
            diffs = []
            for turn in getattr(res, "conversation_turns", []):
                v_out = getattr(turn, "virtual_agent_output", None)
                if v_out and getattr(v_out, "differences", None):
                    for d in v_out.differences:
                        diffs.append(d.description)
            diff_notes = "; ".join(diffs)[:200] if diffs else "Turn mismatch (inspect DFCX Console)"
            icon = "❌ FAILED"
        else:
            passed += 1
            icon = "✅ PASSED"

        rows.append(f"| {display_name} | `{tags}` | {icon} | {diff_notes or '-'} |")
        json_records.append({
            "test_case": display_name,
            "resource": tc_id,
            "tags": list(tc_obj.tags) if (tc_obj and tc_obj.tags) else [],
            "passed": is_pass,
            "status": status_name,
            "details": diff_notes,
        })

    # Optional coverage metrics
    coverage_lines: List[str] = []
    try:
        intent_cov = tc_client.calculate_coverage(coverage_type=1, agent_id=agent_id)
        pct = getattr(intent_cov.intent_coverage, "coverage_score", None)
        if pct is not None:
            coverage_lines.append(f"- **Intent Coverage:** {pct * 100:.1f}%")
    except Exception:
        pass
    try:
        trans_cov = tc_client.calculate_coverage(coverage_type=2, agent_id=agent_id)
        pct = getattr(trans_cov.transition_coverage, "coverage_score", None)
        if pct is not None:
            coverage_lines.append(f"- **Transition Coverage:** {pct * 100:.1f}%")
    except Exception:
        pass

    md_lines = [
        f"### Dialogflow CX Test Results (`{args.env}` — {target_label})",
        "",
        f"**Passed:** {passed} / {passed + failed} | **Failed:** {failed}",
        *coverage_lines,
        "",
        "| Test Case | Tags | Status | Details |",
        "| :--- | :--- | :--- | :--- |",
        *rows,
    ]
    report = "\n".join(md_lines)
    print("\n" + report + "\n")
    append_github_summary(report)

    if args.report_json:
        report_path = Path(args.report_json)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps({"env": args.env, "passed": passed, "failed": failed, "results": json_records}, indent=2),
            encoding="utf-8",
        )

    return 1 if failed > 0 else 0


# ---------------------------------------------------------------------------
# Subcommand: rollback (GCS snapshot OR previous DFCX Environment history)
# ---------------------------------------------------------------------------

def cmd_rollback(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    env_cfg = resolve_env(cfg, args.env)
    agent_id = env_cfg["agent_id"]

    creds = get_credentials()
    if args.gcs_uri:
        print(f"[rollback] Restoring '{args.env}' ({agent_id}) from GCS snapshot {args.gcs_uri}...")
        agents = Agents(creds=creds)
        ops = Operations(creds=creds)
        lro_name = agents.restore_agent(agent_id=agent_id, gcs_bucket_uri=args.gcs_uri)
        wait_for_lro(ops, lro_name)
        print("[rollback] Snapshot restore complete. Re-applying environment webhook URLs...")
        _apply_webhook_overrides(agent_id, env_cfg.get("webhooks", {}), creds=creds)
        append_github_summary(
            f"### Rollback Complete (`{args.env}`)\n- **Restored Snapshot:** `{args.gcs_uri}`"
        )
        return 0

    if args.previous_version:
        dfcx_env_name = env_cfg.get("dfcx_environment_name")
        envs_client = Environments(creds=creds)
        env_map = envs_client.get_environments_map(agent_id=agent_id, reverse=True) or {}
        env_resource = env_map.get(dfcx_env_name)
        if not env_resource:
            raise ValueError(f"DFCX Environment '{dfcx_env_name}' not found on '{args.env}'.")

        history = envs_client.lookup_environment_history(environment_id=env_resource) or []
        if len(history) < 2:
            raise RuntimeError(
                f"Environment '{dfcx_env_name}' has only {len(history)} history entry; nothing to roll back to."
            )
        prev_snapshot = history[1]
        print(f"[rollback] Reverting '{dfcx_env_name}' to previous Environment history snapshot...")
        reverted: List[str] = []
        for vc in prev_snapshot.version_configs:
            lro = envs_client.deploy_flow_to_environment(
                environment_id=env_resource,
                flow_version=vc.version,
            )
            lro.result(timeout=300)
            reverted.append(vc.version)
            print(f"  Reverted flow version -> {vc.version}")

        append_github_summary(
            f"### Environment Rollback Complete (`{args.env}` / `{dfcx_env_name}`)\n"
            + "\n".join(f"- `{v}`" for v in reverted)
        )
        return 0

    raise ValueError("Specify either --gcs-uri or --previous-version.")


# ---------------------------------------------------------------------------
# Subcommand: list-backups
# ---------------------------------------------------------------------------

def cmd_list_backups(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    env_cfg = resolve_env(cfg, args.env)
    bucket_name = env_cfg["backup_bucket"]
    prefix = f"backups/{args.env}/"

    gcs_client = storage.Client(project=env_cfg["project_id"], credentials=get_credentials())
    blobs = sorted(
        gcs_client.list_blobs(bucket_name, prefix=prefix),
        key=lambda b: b.updated or dt.datetime.min.replace(tzinfo=dt.timezone.utc),
        reverse=True,
    )
    if not blobs:
        print(f"No backups found under gs://{bucket_name}/{prefix}")
        return 0

    print(f"Recent backups for '{args.env}':")
    for b in blobs[: args.limit]:
        ts = b.updated.strftime("%Y-%m-%d %H:%M:%S UTC") if b.updated else "unknown"
        print(f"  gs://{bucket_name}/{b.name}  ({b.size:,} bytes, {ts})")
    return 0


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Dialogflow CX CI/CD CLI powered by dfcx-scrapi."
    )
    parser.add_argument(
        "--config",
        default="config/environments.yaml",
        help="Path to environments.yaml (default: config/environments.yaml)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_exp = sub.add_parser("export", help="Export DFCX agent as JSON_PACKAGE into a local directory")
    p_exp.add_argument("--env", required=True, choices=["dev", "staging", "prod"])
    p_exp.add_argument("--out", default="agent", help="Output directory (default: agent)")
    p_exp.add_argument("--keep-gcs-temp", action="store_true", help="Do not delete temp GCS export zip")
    p_exp.set_defaults(func=cmd_export)

    p_bak = sub.add_parser("backup", help="Create a timestamped BLOB backup snapshot in GCS")
    p_bak.add_argument("--env", required=True, choices=["dev", "staging", "prod"])
    p_bak.add_argument("--tag", default="snapshot", help="Label appended to backup filename")
    p_bak.set_defaults(func=cmd_backup)

    p_lint = sub.add_parser("lint", help="Run static JSON hygiene checks and optional live validate_agent")
    p_lint.add_argument("--source", default="agent", help="Path to JSON_PACKAGE directory")
    p_lint.add_argument("--env", choices=["dev", "staging", "prod"], help="Optional live DFCX env to validate")
    p_lint.set_defaults(func=cmd_lint)

    p_dep = sub.add_parser("deploy", help="Deploy JSON_PACKAGE to target env with webhook swap & versioning")
    p_dep.add_argument("--env", required=True, choices=["dev", "staging", "prod"])
    p_dep.add_argument("--source", default="agent", help="Path to JSON_PACKAGE directory")
    p_dep.add_argument("--version-tag", help="Flow Version display name (default: <env>-<timestamp>)")
    p_dep.add_argument("--skip-versioning", action="store_true", help="Restore DRAFT only; skip Flow Versions")
    p_dep.set_defaults(func=cmd_deploy)

    p_test = sub.add_parser("test", help="Run Dialogflow CX native Test Cases")
    p_test.add_argument("--env", required=True, choices=["dev", "staging", "prod"])
    p_test.add_argument("--use-environment", action="store_true", help="Run tests against DFCX Environment instead of DRAFT")
    p_test.add_argument("--tags", nargs="*", help="Filter test cases by tag(s), e.g. #smoke")
    p_test.add_argument("--report-json", help="Optional path to write JSON test report")
    p_test.set_defaults(func=cmd_test)

    p_rb = sub.add_parser("rollback", help="Roll back an environment from GCS snapshot or Environment history")
    p_rb.add_argument("--env", required=True, choices=["dev", "staging", "prod"])
    group = p_rb.add_mutually_exclusive_group(required=True)
    group.add_argument("--gcs-uri", help="GCS BLOB snapshot URI to restore")
    group.add_argument("--previous-version", action="store_true", help="Revert DFCX Environment to previous Flow Versions")
    p_rb.set_defaults(func=cmd_rollback)

    p_lb = sub.add_parser("list-backups", help="List recent GCS backup snapshots")
    p_lb.add_argument("--env", required=True, choices=["dev", "staging", "prod"])
    p_lb.add_argument("--limit", type=int, default=10)
    p_lb.set_defaults(func=cmd_list_backups)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.func(args)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

# Verified `dfcx-scrapi` (v2.0+) Implementation Patterns & Gotchas

Use these verified patterns when authoring or debugging Python CI/CD automation for Dialogflow CX (`dfcx-scrapi>=2.0.0`).

---

## 1. Critical Gotchas (Verified Live on `dfcx-scrapi==2.0.0`)

1. **Explicit `pandas` dependency:** `dfcx_scrapi.core.intents` imports `pandas` at module load time, even though `dfcx-scrapi==2.0.0` does not always pull it in as a required wheel. Always pin:
   ```text
   dfcx-scrapi>=2.0.0
   google-cloud-storage>=2.14.0
   pandas>=2.0.0
   pyyaml>=6.0.1
   ```
   Recommend Python **3.11 or 3.12** in CI runners and local `.venv`s.
2. **Workload Identity Federation (`external_account`) credential scoping:**
   `ScrapiBase.__init__()` calls `google.auth.default()` with **no scopes** and immediately refreshes before attaching scopes. That works on local user ADC, but fails on WIF (`external_account`) credentials in GitHub Actions / GitLab CI.
   **Fix:** Always load pre-scoped credentials once and pass `creds=creds` explicitly into every `dfcx-scrapi` client:
   ```python
   import google.auth

   CLOUD_PLATFORM_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]

   def get_credentials():
       creds, _ = google.auth.default(scopes=CLOUD_PLATFORM_SCOPES)
       return creds
   ```
3. **`export_agent` and `restore_agent` return LRO ID strings (not LRO objects):**
   Always poll them via `dfcx_scrapi.core.operations.Operations(creds=creds).get_lro(lro_name)` until `op.done` is `True` (and check `op.error.code != 0`). By contrast, `Versions.create_version()` and `Environments.deploy_flow_to_environment()` return standard LRO objects where you call `.result(timeout=300)`.
4. **Regional endpoints:** Always pass full resource names (`projects/<project>/locations/<region>/agents/<uuid>`). `dfcx-scrapi`'s `_set_region()` automatically routes to `<region>-dialogflow.googleapis.com:443` and sets `quota_project_id`.

---

## 2. Core `dfcx-scrapi` Class Map

| Operation | Class & Method | Return Type / Note |
| :--- | :--- | :--- |
| Export `JSON_PACKAGE` or `BLOB` | `Agents(creds=c).export_agent(agent_id, gcs_bucket_uri, data_format="JSON_PACKAGE" \| "BLOB")` | LRO ID `str` -> poll with `Operations.get_lro()` |
| Restore from GCS zip/blob | `Agents(creds=c).restore_agent(agent_id, gcs_bucket_uri)` | LRO ID `str` -> poll with `Operations.get_lro()` |
| Live agent validation | `Agents(creds=c).validate_agent(agent_id)` | `dict` (`flow_validation_results`) |
| Swap env webhook URLs | `Webhooks(creds=c).list_webhooks(agent_id)` + `update_webhook(webhook_id, webhook_obj=wh)` | Overwrite `wh.generic_web_service.uri` post-restore |
| Snapshot Flow Version | `Versions(creds=c).create_version(flow_id, display_name, description)` | LRO object -> `.result(timeout=300)` |
| Create / Update Environment | `Environments(creds=c).create_environment(...)` / `deploy_flow_to_environment(env_id, flow_version)` | LRO object -> `.result(timeout=300)` |
| Instant Env Rollback | `Environments(creds=c).lookup_environment_history(env_id)` | `history[1].version_configs` = previous snapshot |
| Run Native Test Cases | `TestCases(creds=c).batch_run_test_cases(test_cases, agent_id, environment=env_id)` | `BatchRunTestCasesResponse` (blocks until done) |
| Coverage Metrics | `TestCases(creds=c).calculate_coverage(coverage_type=1 \| 2, agent_id=agent_id)` | `1` = Intent coverage, `2` = Transition coverage |

---

## 3. Deterministic `JSON_PACKAGE` Formatting (Clean PR Diffs)

When unpacking an exported `JSON_PACKAGE` zip into Git, always normalize every `.json` file so diffs only show real edits:
```python
import json
from pathlib import Path

for path in sorted(Path("agent").rglob("*.json")):
    data = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
```

---

## 4. LRO Polling Helper

```python
import time
from dfcx_scrapi.core.operations import Operations

def wait_for_lro(ops: Operations, lro_name: str, timeout_sec: int = 300, poll_sec: float = 3.0):
    deadline = time.time() + timeout_sec
    while True:
        op = ops.get_lro(lro_name)
        if op.done:
            if op.error and op.error.code != 0:
                raise RuntimeError(f"LRO failed ({op.error.code}): {op.error.message}")
            return op
        if time.time() >= deadline:
            raise TimeoutError(f"Timed out waiting for LRO: {lro_name}")
        time.sleep(poll_sec)
```

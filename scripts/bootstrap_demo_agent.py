#!/usr/bin/env python3
"""Provision and seed the Dialogflow CX CI/CD demo environment in GCP.

Idempotently creates:
  1. GCS bucket for deployment artifacts & pre-deploy rollback snapshots
  2. Three Dialogflow CX agents: dev, staging, prod
  3. A sample Retail Order & Returns Support agent in `dev` with:
     - 2 flows (Default Start Flow + Returns Flow)
     - 4 intents with training phrases
     - 3 pages + transition routes
     - 1 configurable webhook (`order-lookup-webhook`) for env URL swapping
     - 4 golden native Dialogflow CX Test Cases
  4. A local gitignored `.env` file ready for `scripts/dfcx_cicd.py`
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Dict, List

from dfcx_scrapi.core.agents import Agents
from dfcx_scrapi.core.flows import Flows
from dfcx_scrapi.core.intents import Intents
from dfcx_scrapi.core.pages import Pages
from dfcx_scrapi.core.test_cases import TestCases
from dfcx_scrapi.core.webhooks import Webhooks
from google.api_core.exceptions import Conflict
from google.cloud import dialogflowcx_v3beta1 as dfcx
from google.cloud import storage

INTENT_SPECS: Dict[str, List[str]] = {
    "order.status": [
        "Where is my order?",
        "Check my order status",
        "Track my parcel",
        "Has my order shipped yet?",
        "Order tracking update",
        "What is the status of my delivery?",
    ],
    "order.return": [
        "I want to return an item",
        "How do I get a refund?",
        "Start a return",
        "Send back my order",
        "What is your return policy?",
        "Request a refund for my purchase",
    ],
    "billing.inquiry": [
        "Question about my invoice",
        "I was charged twice",
        "I have a billing issue",
        "Download my receipt",
        "Check my payment history",
    ],
    "support.escalate": [
        "Speak to a human",
        "Transfer me to an agent",
        "Talk to customer support",
        "I need a real person",
        "Connect me to an advisor",
    ],
}


def ensure_bucket(project_id: str, bucket_name: str, location: str) -> str:
    client = storage.Client(project=project_id)
    bucket = client.bucket(bucket_name)
    if bucket.exists():
        print(f"  [ok] GCS bucket already exists: gs://{bucket_name}")
        return bucket_name
    try:
        bucket.storage_class = "STANDARD"
        client.create_bucket(bucket, location=location)
        print(f"  [created] GCS bucket: gs://{bucket_name} ({location})")
    except Conflict:
        print(f"  [ok] GCS bucket already exists: gs://{bucket_name}")
    return bucket_name


def ensure_agent(agents_client: Agents, project_id: str, location: str, display_name: str) -> str:
    existing = agents_client.list_agents(project_id=project_id, location_id=location) or []
    for ag in existing:
        if ag.display_name == display_name:
            print(f"  [ok] Agent '{display_name}' already exists: {ag.name}")
            return ag.name

    agent_obj = dfcx.Agent(
        display_name=display_name,
        default_language_code="en",
        time_zone="Europe/London",
        description="Dialogflow CX CI/CD demonstration agent managed via dfcx-scrapi.",
    )
    created = agents_client.create_agent(
        project_id=project_id,
        gcp_region=location,
        obj=agent_obj,
    )
    print(f"  [created] Agent '{display_name}': {created.name}")
    return created.name


def seed_dev_agent(agent_id: str) -> None:
    print(f"\n[seed] Populating sample Retail Support agent in DEV ({agent_id})...")
    intents_client = Intents()
    flows_client = Flows()
    pages_client = Pages()
    webhooks_client = Webhooks()
    tc_client = TestCases()

    # 1. Webhook (disabled by default so golden tests run deterministically without a live backend)
    existing_whs = {w.display_name: w for w in (webhooks_client.list_webhooks(agent_id=agent_id) or [])}
    if "order-lookup-webhook" not in existing_whs:
        wh = dfcx.Webhook(
            display_name="order-lookup-webhook",
            disabled=True,
            generic_web_service=dfcx.Webhook.GenericWebService(
                uri="https://dev-api.example-retail.internal/v1/orders",
            ),
        )
        webhooks_client.create_webhook(agent_id=agent_id, obj=wh)
        print("  [created] Webhook 'order-lookup-webhook' (DEV URI)")
    else:
        print("  [ok] Webhook 'order-lookup-webhook' already exists")

    # 2. Intents
    intent_map = intents_client.get_intents_map(agent_id=agent_id, reverse=True) or {}
    for display_name, phrases in INTENT_SPECS.items():
        if display_name in intent_map:
            print(f"  [ok] Intent '{display_name}' already exists")
            continue
        tp_protos = [
            dfcx.Intent.TrainingPhrase(
                parts=[dfcx.Intent.TrainingPhrase.Part(text=p)],
                repeat_count=1,
            )
            for p in phrases
        ]
        intent_proto = dfcx.Intent(
            display_name=display_name,
            training_phrases=tp_protos,
        )
        created = intents_client.create_intent(agent_id=agent_id, obj=intent_proto)
        intent_map[display_name] = created.name
        print(f"  [created] Intent '{display_name}' ({len(phrases)} training phrases)")

    # 3. Flows
    flow_map = flows_client.get_flows_map(agent_id=agent_id, reverse=True) or {}
    default_flow_id = flow_map["Default Start Flow"]

    if "Returns Flow" not in flow_map:
        returns_flow = dfcx.Flow(
            display_name="Returns Flow",
            description="Handles product return eligibility and prepaid return label requests.",
            transition_routes=[
                dfcx.TransitionRoute(
                    condition="true",
                    trigger_fulfillment=dfcx.Fulfillment(
                        messages=[
                            dfcx.ResponseMessage(
                                text=dfcx.ResponseMessage.Text(
                                    text=[
                                        "I can help you start a return or refund. Eligible items can be "
                                        "returned within 30 days of delivery. Would you like a prepaid return label?"
                                    ]
                                )
                            )
                        ]
                    ),
                )
            ],
        )
        created_flow = flows_client.create_flow(agent_id=agent_id, obj=returns_flow)
        flow_map["Returns Flow"] = created_flow.name
        print("  [created] Flow 'Returns Flow'")
    else:
        print("  [ok] Flow 'Returns Flow' already exists")
    returns_flow_id = flow_map["Returns Flow"]

    # 4. Pages in Default Start Flow
    page_map = pages_client.get_pages_map(flow_id=default_flow_id, reverse=True) or {}
    page_specs = {
        "Order Status": (
            "I can help you check your order status! Your latest order is currently in transit "
            "and expected to arrive tomorrow."
        ),
        "Billing Help": (
            "I can help with invoices and payments. You can download any receipt from your "
            "account billing portal, or share your invoice number for assistance."
        ),
        "Human Handoff": (
            "Of course — connecting you to a customer support advisor now. Please hold a moment."
        ),
    }
    for page_name, response_text in page_specs.items():
        if page_name in page_map:
            print(f"  [ok] Page '{page_name}' already exists")
            continue
        page_proto = dfcx.Page(
            display_name=page_name,
            entry_fulfillment=dfcx.Fulfillment(
                messages=[
                    dfcx.ResponseMessage(
                        text=dfcx.ResponseMessage.Text(text=[response_text])
                    )
                ]
            ),
        )
        created_page = pages_client.create_page(flow_id=default_flow_id, obj=page_proto)
        page_map[page_name] = created_page.name
        print(f"  [created] Page '{page_name}'")

    # 5. Wire transition routes on Default Start Flow
    default_flow = flows_client.get_flow(flow_id=default_flow_id)
    existing_route_intents = {r.intent for r in default_flow.transition_routes if r.intent}
    desired_routes = [
        ("order.status", {"target_page": page_map["Order Status"]}),
        ("order.return", {"target_flow": returns_flow_id}),
        ("billing.inquiry", {"target_page": page_map["Billing Help"]}),
        ("support.escalate", {"target_page": page_map["Human Handoff"]}),
    ]
    added_routes = 0
    for intent_name, target_kwargs in desired_routes:
        intent_res = intent_map[intent_name]
        if intent_res not in existing_route_intents:
            default_flow.transition_routes.append(
                dfcx.TransitionRoute(intent=intent_res, **target_kwargs)
            )
            added_routes += 1
    if added_routes:
        flows_client.update_flow(flow_id=default_flow_id, obj=default_flow)
        print(f"  [updated] Wired {added_routes} transition route(s) on 'Default Start Flow'")
    else:
        print("  [ok] Transition routes already wired on 'Default Start Flow'")

    # 6. Golden Native Dialogflow CX Test Cases
    existing_tcs = {tc.display_name for tc in (tc_client.list_test_cases(agent_id=agent_id) or [])}
    tc_specs = [
        (
            "TC-01: Order Status Inquiry",
            ["#smoke", "#orders"],
            "Where is my order?",
            intent_map["order.status"],
            page_map["Order Status"],
            page_specs["Order Status"],
        ),
        (
            "TC-02: Start a Return",
            ["#smoke", "#returns"],
            "I want to return an item",
            intent_map["order.return"],
            f"{returns_flow_id}/pages/START_PAGE",
            "I can help you start a return or refund. Eligible items can be "
            "returned within 30 days of delivery. Would you like a prepaid return label?",
        ),
        (
            "TC-03: Billing & Invoice Inquiry",
            ["#billing"],
            "Question about my invoice",
            intent_map["billing.inquiry"],
            page_map["Billing Help"],
            page_specs["Billing Help"],
        ),
        (
            "TC-04: Escalate to Human Advisor",
            ["#escalation"],
            "Transfer me to an agent",
            intent_map["support.escalate"],
            page_map["Human Handoff"],
            page_specs["Human Handoff"],
        ),
    ]
    for tc_name, tags, user_utterance, expected_intent, expected_page, expected_text in tc_specs:
        if tc_name in existing_tcs:
            print(f"  [ok] Test Case '{tc_name}' already exists")
            continue
        tc_proto = dfcx.TestCase(
            display_name=tc_name,
            tags=tags,
            notes="Golden regression test case managed in Git CI/CD.",
            test_case_conversation_turns=[
                dfcx.ConversationTurn(
                    user_input=dfcx.ConversationTurn.UserInput(
                        input=dfcx.QueryInput(
                            text=dfcx.TextInput(text=user_utterance),
                            language_code="en",
                        ),
                        is_webhook_enabled=False,
                        enable_sentiment_analysis=False,
                    ),
                    virtual_agent_output=dfcx.ConversationTurn.VirtualAgentOutput(
                        triggered_intent=dfcx.Intent(name=expected_intent),
                        current_page=dfcx.Page(name=expected_page),
                        text_responses=[
                            dfcx.ResponseMessage.Text(text=[expected_text])
                        ],
                    ),
                )
            ],
        )
        tc_client.create_test_case(test_case=tc_proto, agent_id=agent_id)
        print(f"  [created] Test Case '{tc_name}' ({', '.join(tags)})")


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap DFCX CI/CD demo agents and GCS bucket.")
    parser.add_argument("--project-id", required=True, help="GCP Project ID")
    parser.add_argument("--location", default="europe-west2", help="Dialogflow CX & GCS location")
    parser.add_argument("--prefix", default="dfcx-cicd-demo", help="Agent display name prefix")
    parser.add_argument("--bucket", help="GCS bucket name (default: <project-id>-dfcx-cicd-backups)")
    parser.add_argument("--write-env", default=".env", help="Write local .env file (default: .env)")
    args = parser.parse_args()

    bucket_name = args.bucket or f"{args.project_id}-dfcx-cicd-backups"

    print(f"Bootstrapping Dialogflow CX CI/CD Demo in project={args.project_id}, location={args.location}\n")
    ensure_bucket(args.project_id, bucket_name, args.location)

    agents_client = Agents()
    dev_id = ensure_agent(agents_client, args.project_id, args.location, f"{args.prefix}-dev")
    staging_id = ensure_agent(agents_client, args.project_id, args.location, f"{args.prefix}-staging")
    prod_id = ensure_agent(agents_client, args.project_id, args.location, f"{args.prefix}-prod")

    seed_dev_agent(dev_id)

    env_content = (
        f"GCP_PROJECT_ID={args.project_id}\n"
        f"DFCX_LOCATION={args.location}\n"
        f"DFCX_BACKUP_BUCKET={bucket_name}\n"
        f"DFCX_DEV_AGENT_ID={dev_id}\n"
        f"DFCX_STAGING_AGENT_ID={staging_id}\n"
        f"DFCX_PROD_AGENT_ID={prod_id}\n"
    )
    if args.write_env:
        Path(args.write_env).write_text(env_content, encoding="utf-8")
        print(f"\n[done] Wrote local environment file: {args.write_env} (gitignored)")

    print("\nAdd these as GitHub Repository Variables (Settings -> Secrets and variables -> Actions -> Variables):")
    print(env_content)
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env bash
# Configure Workload Identity Federation (WIF) so GitHub Actions can
# authenticate to Google Cloud with zero long-lived Service Account JSON keys.
#
# Usage:
#   ./scripts/setup_wif.sh <GCP_PROJECT_ID> <GITHUB_OWNER/GITHUB_REPO>
#
# Example:
#   ./scripts/setup_wif.sh my-gcp-project my-org/dfcx-cicd-demo

set -euo pipefail

if [ "$#" -lt 2 ]; then
  echo "Usage: $0 <GCP_PROJECT_ID> <GITHUB_OWNER/GITHUB_REPO>" >&2
  exit 1
fi

PROJECT_ID="$1"
GITHUB_REPO="$2"
POOL_ID="github-actions-pool"
PROVIDER_ID="github-oidc-provider"
SA_NAME="dfcx-cicd-runner"
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

PROJECT_NUMBER="$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')"

echo "Enabling required APIs in ${PROJECT_ID}..."
gcloud services enable \
  dialogflow.googleapis.com \
  storage.googleapis.com \
  iam.googleapis.com \
  iamcredentials.googleapis.com \
  sts.googleapis.com \
  --project="${PROJECT_ID}"

echo "Creating Service Account ${SA_EMAIL} (if not exists)..."
if ! gcloud iam service-accounts describe "${SA_EMAIL}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud iam service-accounts create "${SA_NAME}" \
    --display-name="Dialogflow CX CI/CD Runner" \
    --project="${PROJECT_ID}"
  echo "Waiting briefly for Service Account IAM propagation..."
  sleep 8
fi

echo "Granting Dialogflow Admin, Storage Object Admin & Service Usage Consumer roles..."
for ROLE in "roles/dialogflow.admin" "roles/storage.objectAdmin" "roles/serviceusage.serviceUsageConsumer"; do
  gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${SA_EMAIL}" \
    --role="${ROLE}" \
    --condition=None \
    --quiet >/dev/null
done

echo "Creating Workload Identity Pool '${POOL_ID}' (if not exists)..."
gcloud iam workload-identity-pools describe "${POOL_ID}" \
  --location="global" \
  --project="${PROJECT_ID}" >/dev/null 2>&1 || \
  gcloud iam workload-identity-pools create "${POOL_ID}" \
    --location="global" \
    --display-name="GitHub Actions Pool" \
    --project="${PROJECT_ID}"

echo "Creating OIDC Provider '${PROVIDER_ID}' (if not exists)..."
gcloud iam workload-identity-pools providers describe "${PROVIDER_ID}" \
  --workload-identity-pool="${POOL_ID}" \
  --location="global" \
  --project="${PROJECT_ID}" >/dev/null 2>&1 || \
  gcloud iam workload-identity-pools providers create-oidc "${PROVIDER_ID}" \
    --workload-identity-pool="${POOL_ID}" \
    --location="global" \
    --issuer-uri="https://token.actions.githubusercontent.com" \
    --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.actor=assertion.actor" \
    --attribute-condition="assertion.repository=='${GITHUB_REPO}'" \
    --project="${PROJECT_ID}"

echo "Binding GitHub repository '${GITHUB_REPO}' to ${SA_EMAIL}..."
WIF_PRINCIPAL_SET="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL_ID}/attribute.repository/${GITHUB_REPO}"
gcloud iam service-accounts add-iam-policy-binding "${SA_EMAIL}" \
  --project="${PROJECT_ID}" \
  --role="roles/iam.workloadIdentityUser" \
  --member="${WIF_PRINCIPAL_SET}" \
  --quiet >/dev/null

echo "Granting Service Usage Consumer to WIF principalSet for quota_project_id headers..."
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="${WIF_PRINCIPAL_SET}" \
  --role="roles/serviceusage.serviceUsageConsumer" \
  --condition=None \
  --quiet >/dev/null

WIF_PROVIDER="projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL_ID}/providers/${PROVIDER_ID}"

echo ""
echo "Workload Identity Federation configured successfully!"
echo "Add these two GitHub Repository Variables (Settings -> Secrets and variables -> Actions -> Variables):"
echo "  GCP_WIF_PROVIDER=${WIF_PROVIDER}"
echo "  GCP_WIF_SERVICE_ACCOUNT=${SA_EMAIL}"

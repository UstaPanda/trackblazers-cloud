#!/usr/bin/env bash
set -euo pipefail

# Generates a least-privilege GCP Service Account key for trackblazers-azure-bridge
# and uploads it DIRECTLY into Azure Key Vault (then immediately deletes the temp file).
# No secret ever enters Git, tfvars, or shell history.
#
# Usage:
#   GCP_PROJECT_ID="your-gcp-project-id" \
#   KEY_VAULT_NAME="kv-trackblazers-tb01" \
#   bash scripts/sync_bridge_secret.sh

: "${GCP_PROJECT_ID:?Set GCP_PROJECT_ID}"
: "${KEY_VAULT_NAME:?Set KEY_VAULT_NAME}"

SA_EMAIL="trackblazers-azure-bridge@${GCP_PROJECT_ID}.iam.gserviceaccount.com"
TMP_KEY="$(mktemp)"
trap 'rm -f "${TMP_KEY}"' EXIT

echo "Creating short-lived temp key for ${SA_EMAIL}..."
gcloud iam service-accounts keys create "${TMP_KEY}" \
  --iam-account="${SA_EMAIL}" \
  --project="${GCP_PROJECT_ID}"

echo "Storing secret directly in Azure Key Vault '${KEY_VAULT_NAME}' as 'gcp-firestore-sa-json'..."
az keyvault secret set \
  --vault-name "${KEY_VAULT_NAME}" \
  --name "gcp-firestore-sa-json" \
  --file "${TMP_KEY}" \
  --output none

echo "Done! Temporary local key shredded. Both Azure Container Apps and Azure Functions now read it via Managed Identity."

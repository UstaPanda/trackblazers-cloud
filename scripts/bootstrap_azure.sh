#!/usr/bin/env bash
set -euo pipefail

# One-time Azure bootstrap:
# 1. $5 USD monthly budget alert (before building app resources)
# 2. Terraform remote state storage account (rg-trackblazers-tfstate / tfstate)
# 3. Microsoft Entra ID User-Login App Registration (SPA + API scope)
# 4. GitHub Actions OIDC App Registration + Federated Credentials (PR & main)
#
# Usage:
#   GITHUB_REPO="owner/trackblazers-cloud" \
#   FRONTEND_URL="https://<hosting-site>.web.app" \
#   ALERT_EMAIL="you@example.com" \
#   UNIQUE_SUFFIX="tb01" \
#   bash scripts/bootstrap_azure.sh

: "${GITHUB_REPO:?Set GITHUB_REPO=owner/repo}"
: "${FRONTEND_URL:?Set FRONTEND_URL=https://your-site.web.app}"
: "${ALERT_EMAIL:?Set ALERT_EMAIL=your@email.com}"
UNIQUE_SUFFIX="${UNIQUE_SUFFIX:-tb01}"
LOCATION="${AZURE_LOCATION:-eastus2}"

SUB_ID="$(az account show --query id -o tsv)"
TENANT_ID="$(az account show --query tenantId -o tsv)"
STATE_RG="rg-trackblazers-tfstate"
STATE_SA="sttrackblazerstf${UNIQUE_SUFFIX}"

echo "=== 1/4: Creating \$5 USD Azure Budget Alert ==="
START_DATE="$(date -u +%Y-%m-01)"
END_DATE="$(date -u -d '+1 year' +%Y-%m-01 2>/dev/null || echo '2027-12-01')"
az consumption budget create \
  --budget-name "trackblazers-5usd-alert" \
  --amount 5 \
  --category Cost \
  --time-grain Monthly \
  --start-date "${START_DATE}" \
  --end-date "${END_DATE}" \
  --notifications "{\"Actual_80\":{\"enabled\":true,\"operator\":\"GreaterThan\",\"threshold\":80,\"contactEmails\":[\"${ALERT_EMAIL}\"]}}" \
  >/dev/null 2>&1 || echo "Note: If az consumption budget is unsupported on this subscription type, set a \$5 budget alert in Azure Portal -> Cost Management -> Budgets."

echo "=== 2/4: Creating Terraform Remote State Storage ==="
az group create --name "${STATE_RG}" --location "${LOCATION}" -o none
az storage account create \
  --name "${STATE_SA}" \
  --resource-group "${STATE_RG}" \
  --location "${LOCATION}" \
  --sku Standard_LRS \
  --min-tls-version TLS1_2 \
  --allow-blob-public-access false \
  -o none
az storage container create \
  --name tfstate \
  --account-name "${STATE_SA}" \
  --auth-mode login \
  -o none || az storage container create --name tfstate --account-name "${STATE_SA}" -o none

echo "=== 3/4: Creating Microsoft Entra ID Login App (SPA + API) ==="
LOGIN_APP_ID="$(az ad app list --display-name "TrackBlazers Cloud Login" --query "[0].appId" -o tsv)"
if [ -z "${LOGIN_APP_ID}" ]; then
  LOGIN_APP_ID="$(az ad app create \
    --display-name "TrackBlazers Cloud Login" \
    --sign-in-audience AzureADMyOrg \
    --query appId -o tsv)"
fi

LOGIN_OBJ_ID="$(az ad app show --id "${LOGIN_APP_ID}" --query id -o tsv)"
SCOPE_UUID="$(python3 -c 'import uuid; print(uuid.uuid4())')"

az rest --method PATCH \
  --uri "https://graph.microsoft.com/v1.0/applications/${LOGIN_OBJ_ID}" \
  --headers "Content-Type=application/json" \
  --body "{
    \"identifierUris\": [\"api://${LOGIN_APP_ID}\"],
    \"spa\": {
      \"redirectUris\": [
        \"http://localhost:5173\",
        \"${FRONTEND_URL}\"
      ]
    },
    \"api\": {
      \"requestedAccessTokenVersion\": 2,
      \"oauth2PermissionScopes\": [
        {
          \"adminConsentDescription\": \"Access TrackBlazers Cloud API as the signed-in steward\",
          \"adminConsentDisplayName\": \"Access TrackBlazers Cloud API\",
          \"id\": \"${SCOPE_UUID}\",
          \"isEnabled\": true,
          \"type\": \"User\",
          \"userConsentDescription\": \"Access TrackBlazers Cloud API on your behalf\",
          \"userConsentDisplayName\": \"Access TrackBlazers Cloud API\",
          \"value\": \"access_as_user\"
        }
      ]
    }
  }" -o none

az ad sp create --id "${LOGIN_APP_ID}" -o none 2>/dev/null || true

echo "=== 4/4: Creating GitHub Actions OIDC App & Federated Credentials ==="
CI_APP_ID="$(az ad app list --display-name "TrackBlazers GitHub OIDC" --query "[0].appId" -o tsv)"
if [ -z "${CI_APP_ID}" ]; then
  CI_APP_ID="$(az ad app create --display-name "TrackBlazers GitHub OIDC" --query appId -o tsv)"
fi
CI_SP_OBJ_ID="$(az ad sp show --id "${CI_APP_ID}" --query id -o tsv 2>/dev/null || az ad sp create --id "${CI_APP_ID}" --query id -o tsv)"

az role assignment create --assignee-object-id "${CI_SP_OBJ_ID}" --assignee-principal-type ServicePrincipal --role Contributor --scope "/subscriptions/${SUB_ID}" -o none
az role assignment create --assignee-object-id "${CI_SP_OBJ_ID}" --assignee-principal-type ServicePrincipal --role "User Access Administrator" --scope "/subscriptions/${SUB_ID}" -o none
az role assignment create --assignee-object-id "${CI_SP_OBJ_ID}" --assignee-principal-type ServicePrincipal --role "Storage Blob Data Contributor" --scope "/subscriptions/${SUB_ID}/resourceGroups/${STATE_RG}/providers/Microsoft.Storage/storageAccounts/${STATE_SA}" -o none

# Federated credential for main branch deploys
az ad app federated-credential create --id "${CI_APP_ID}" --parameters "{
  \"name\": \"github-main\",
  \"issuer\": \"https://token.actions.githubusercontent.com\",
  \"subject\": \"repo:${GITHUB_REPO}:ref:refs/heads/main\",
  \"audiences\": [\"api://AzureADTokenExchange\"]
}" -o none 2>/dev/null || true

# Federated credential for Pull Request terraform plan
az ad app federated-credential create --id "${CI_APP_ID}" --parameters "{
  \"name\": \"github-pr\",
  \"issuer\": \"https://token.actions.githubusercontent.com\",
  \"subject\": \"repo:${GITHUB_REPO}:pull_request\",
  \"audiences\": [\"api://AzureADTokenExchange\"]
}" -o none 2>/dev/null || true

echo ""
echo "=== Azure Bootstrap Complete! Set these GitHub Repository Variables (NOT secrets) ==="
echo "AZURE_SUBSCRIPTION_ID=${SUB_ID}"
echo "AZURE_TENANT_ID=${TENANT_ID}"
echo "AZURE_CLIENT_ID=${CI_APP_ID}"
echo "AZURE_LOCATION=${LOCATION}"
echo "AZURE_UNIQUE_SUFFIX=${UNIQUE_SUFFIX}"
echo "TF_STATE_RG=${STATE_RG}"
echo "TF_STATE_SA=${STATE_SA}"
echo "ENTRA_TENANT_ID=${TENANT_ID}"
echo "ENTRA_CLIENT_ID=${LOGIN_APP_ID}"

#!/usr/bin/env bash
set -euo pipefail

# One-time Google Cloud (No-Billing / Spark Tier) bootstrap:
# 1. Enables control-plane & Spark-compatible APIs (no billing account required)
# 2. Creates GCP Workload Identity Pool & GitHub OIDC Provider
# 3. Creates least-privilege CI/CD Service Account for Terraform + Firebase Hosting
#
# Usage:
#   GCP_PROJECT_ID="your-gcp-project-id" \
#   GITHUB_REPO="owner/trackblazers-cloud" \
#   bash scripts/bootstrap_gcp.sh

: "${GCP_PROJECT_ID:?Set GCP_PROJECT_ID}"
: "${GITHUB_REPO:?Set GITHUB_REPO=owner/repo}"

gcloud config set project "${GCP_PROJECT_ID}"
PROJECT_NUMBER="$(gcloud projects describe "${GCP_PROJECT_ID}" --format='value(projectNumber)')"

echo "=== 1/3: Enabling Billing-Free Core & Firebase/Firestore APIs ==="
gcloud services enable \
  iam.googleapis.com \
  iamcredentials.googleapis.com \
  sts.googleapis.com \
  serviceusage.googleapis.com \
  cloudresourcemanager.googleapis.com \
  firestore.googleapis.com \
  firebase.googleapis.com \
  firebasehosting.googleapis.com

echo "=== 2/3: Creating GitHub OIDC Workload Identity Pool & Provider ==="
POOL_ID="github-oidc-pool"
PROVIDER_ID="github-provider"

gcloud iam workload-identity-pools create "${POOL_ID}" \
  --location="global" \
  --display-name="GitHub Actions OIDC Pool" 2>/dev/null || true

gcloud iam workload-identity-pools providers create-oidc "${PROVIDER_ID}" \
  --location="global" \
  --workload-identity-pool="${POOL_ID}" \
  --display-name="GitHub Actions Provider" \
  --issuer-uri="https://token.actions.githubusercontent.com" \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository" \
  --attribute-condition="assertion.repository == '${GITHUB_REPO}'" 2>/dev/null || true

echo "=== 3/3: Creating GitHub Actions CI/CD Service Account ==="
CI_SA_NAME="trackblazers-gh-ci"
CI_SA_EMAIL="${CI_SA_NAME}@${GCP_PROJECT_ID}.iam.gserviceaccount.com"

gcloud iam service-accounts create "${CI_SA_NAME}" \
  --display-name="TrackBlazers GitHub Actions OIDC CI" 2>/dev/null || true

for ROLE in \
  "roles/datastore.owner" \
  "roles/firebase.admin" \
  "roles/firebasehosting.admin" \
  "roles/iam.serviceAccountAdmin" \
  "roles/resourcemanager.projectIamAdmin" \
  "roles/serviceusage.serviceUsageAdmin"; do
  gcloud projects add-iam-policy-binding "${GCP_PROJECT_ID}" \
    --member="serviceAccount:${CI_SA_EMAIL}" \
    --role="${ROLE}" \
    --quiet >/dev/null
done

gcloud iam service-accounts add-iam-policy-binding "${CI_SA_EMAIL}" \
  --role="roles/iam.workloadIdentityUser" \
  --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL_ID}/attribute.repository/${GITHUB_REPO}" \
  --quiet >/dev/null

WIF_PROVIDER="projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL_ID}/providers/${PROVIDER_ID}"

echo ""
echo "=== Google Cloud Bootstrap Complete! Set these GitHub Repository Variables ==="
echo "GCP_PROJECT_ID=${GCP_PROJECT_ID}"
echo "GCP_REGION=us-central1"
echo "GCP_WORKLOAD_IDENTITY_PROVIDER=${WIF_PROVIDER}"
echo "GCP_CI_SERVICE_ACCOUNT=${CI_SA_EMAIL}"

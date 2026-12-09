locals {
  # Control-plane & Spark-tier APIs that work without a linked billing account
  required_apis = toset([
    "serviceusage.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "iam.googleapis.com",
    "firestore.googleapis.com",
    "firebase.googleapis.com",
    "firebasehosting.googleapis.com",
  ])
}

resource "google_project_service" "apis" {
  for_each           = local.required_apis
  project            = var.gcp_project_id
  service            = each.key
  disable_on_destroy = false
}

# Enable Firebase on the Google Cloud project
resource "google_firebase_project" "default" {
  provider   = google-beta
  project    = var.gcp_project_id
  depends_on = [google_project_service.apis]
}

# Web Frontend Hosting on Google Cloud (Firebase Hosting - Spark Free Tier)
resource "google_firebase_hosting_site" "web" {
  provider   = google-beta
  project    = var.gcp_project_id
  site_id    = var.hosting_site_id
  depends_on = [google_firebase_project.default]
}

# Persistent NoSQL Database on Google Cloud (Cloud Firestore Native Mode)
resource "google_firestore_database" "default" {
  project                     = var.gcp_project_id
  name                        = "(default)"
  location_id                 = var.gcp_region
  type                        = "FIRESTORE_NATIVE"
  concurrency_mode            = "OPTIMISTIC"
  app_engine_integration_mode = "DISABLED"
  deletion_policy             = "DELETE"

  depends_on = [google_project_service.apis]
}

# Least-privilege GCP Service Account for cross-cloud Azure -> GCP Firestore access
resource "google_service_account" "azure_bridge" {
  project      = var.gcp_project_id
  account_id   = "trackblazers-azure-bridge"
  display_name = "TrackBlazers Azure-to-GCP Firestore Bridge"
  description  = "Used by Azure Container Apps & Azure Functions (stored in Azure Key Vault) to access GCP Firestore."
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "bridge_firestore_user" {
  project = var.gcp_project_id
  role    = "roles/datastore.user"
  member  = "serviceAccount:${google_service_account.azure_bridge.email}"
}

variable "gcp_project_id" {
  type        = string
  description = "Existing Google Cloud / Firebase project ID (Spark no-billing tier supported)."
}

variable "gcp_region" {
  type        = string
  default     = "us-central1"
  description = "Google Cloud region for Cloud Firestore."
}

variable "hosting_site_id" {
  type        = string
  description = "Globally unique Firebase Hosting site ID (e.g. trackblazers-cloud-web)."
}

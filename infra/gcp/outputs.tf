output "gcp_project_id" {
  value = var.gcp_project_id
}

output "firebase_hosting_site_id" {
  value = google_firebase_hosting_site.web.site_id
}

output "firebase_hosting_url" {
  value = "https://${google_firebase_hosting_site.web.site_id}.web.app"
}

output "firestore_database_name" {
  value = google_firestore_database.default.name
}

output "bridge_service_account_email" {
  value = google_service_account.azure_bridge.email
}

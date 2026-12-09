variable "location" {
  type        = string
  default     = "eastus2"
  description = "Azure region for all resources."
}

variable "project_prefix" {
  type        = string
  default     = "trackblazers"
  description = "Short lowercase prefix for resource naming."
}

variable "unique_suffix" {
  type        = string
  description = "Short unique lowercase alphanumeric suffix (4-8 chars) for globally unique Azure names."
}

variable "entra_tenant_id" {
  type        = string
  description = "Microsoft Entra ID Tenant ID for JWT verification."
}

variable "entra_client_id" {
  type        = string
  description = "Microsoft Entra ID App Registration Client ID for JWT audience verification."
}

variable "gcp_project_id" {
  type        = string
  description = "Google Cloud Project ID hosting Cloud Firestore and Firebase Hosting."
}

variable "gcp_project_number" {
  type        = string
  default     = "683088195753"
  description = "Google Cloud Project Number for Azure-to-GCP Workload Identity Federation."
}

variable "frontend_origin" {
  type        = string
  description = "Allowed frontend origin URL on Google Cloud Firebase Hosting (e.g. https://site.web.app)."
}

variable "backend_image" {
  type        = string
  default     = "mcr.microsoft.com/azuredocs/containerapps-helloworld:latest"
  description = "Container image URI on public ghcr.io for the FastAPI backend."
}

variable "function_image" {
  type        = string
  default     = "mcr.microsoft.com/azure-functions/python:4-python3.12"
  description = "Container image URI on public ghcr.io for the Azure Functions racecard processor."
}

data "azurerm_client_config" "current" {}

locals {
  rg_name      = "rg-${var.project_prefix}-cloud"
  kv_name      = "kv-${var.project_prefix}-${var.unique_suffix}"
  storage_name = lower("st${var.project_prefix}${var.unique_suffix}")
  cors_origins = join(",", compact([
    var.frontend_origin,
    "http://localhost:5173",
  ]))
}

resource "azurerm_resource_group" "main" {
  name     = local.rg_name
  location = var.location
  tags = {
    project = "trackblazers-cloud"
    managed = "terraform"
  }
}

# Shared User-Assigned Managed Identity for Container Apps & Azure Functions
# (Eliminates circular RBAC dependencies on Key Vault secret references)
resource "azurerm_user_assigned_identity" "workload" {
  name                = "id-${var.project_prefix}-workload"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
}

# Key Vault (secrets referenced via Managed Identity)
resource "azurerm_key_vault" "main" {
  name                       = local.kv_name
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  soft_delete_retention_days = 7
  purge_protection_enabled   = false
}

resource "azurerm_role_assignment" "terraform_kv_officer" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_role_assignment" "workload_kv_user" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.workload.principal_id
}

resource "random_password" "analysis_signing_key" {
  length  = 40
  special = false
}

resource "azurerm_key_vault_secret" "analysis_signing_key" {
  name         = "analysis-signing-key"
  value        = random_password.analysis_signing_key.result
  key_vault_id = azurerm_key_vault.main.id
  depends_on   = [azurerm_role_assignment.terraform_kv_officer]
}

# Keyless Azure -> GCP Workload Identity Federation config stored in Key Vault
# (Zero static GCP service account private keys anywhere)
resource "azurerm_key_vault_secret" "gcp_firestore_sa_json" {
  name = "gcp-firestore-sa-json"
  value = jsonencode({
    type                              = "azure_wif"
    project_id                        = var.gcp_project_id
    azure_audience                    = "api://AzureADTokenExchange"
    audience                          = "//iam.googleapis.com/projects/${var.gcp_project_number}/locations/global/workloadIdentityPools/azure-oidc-pool/providers/azure-entra-provider"
    service_account_impersonation_url = "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/trackblazers-azure-bridge@${var.gcp_project_id}.iam.gserviceaccount.com:generateAccessToken"
  })
  key_vault_id = azurerm_key_vault.main.id
  depends_on   = [azurerm_role_assignment.terraform_kv_officer]
}

# Private Blob Storage for uploaded racecard CSVs
resource "azurerm_storage_account" "data" {
  name                            = local.storage_name
  resource_group_name             = azurerm_resource_group.main.name
  location                        = azurerm_resource_group.main.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = true
}

resource "azurerm_storage_container" "uploads" {
  name                  = "uploads"
  storage_account_id    = azurerm_storage_account.data.id
  container_access_type = "private"
}

resource "azurerm_storage_queue" "racecard_uploads" {
  name               = "racecard-uploads"
  storage_account_id = azurerm_storage_account.data.id
}

# Storage connection string kept strictly inside Key Vault for KEDA queue scaling & Functions host
resource "azurerm_key_vault_secret" "storage_connection_string" {
  name         = "storage-connection-string"
  value        = azurerm_storage_account.data.primary_connection_string
  key_vault_id = azurerm_key_vault.main.id
  depends_on   = [azurerm_role_assignment.terraform_kv_officer]
}

# Event Grid routes BlobCreated events from private container 'uploads/' to the Storage Queue
resource "azurerm_eventgrid_system_topic" "storage" {
  name                   = "evgt-${var.project_prefix}-${var.unique_suffix}"
  resource_group_name    = azurerm_resource_group.main.name
  location               = azurerm_resource_group.main.location
  source_arm_resource_id = azurerm_storage_account.data.id
  topic_type             = "Microsoft.Storage.StorageAccounts"
}

resource "azurerm_eventgrid_system_topic_event_subscription" "csv_uploaded" {
  name                 = "evgs-racecard-csv-uploaded"
  system_topic         = azurerm_eventgrid_system_topic.storage.name
  resource_group_name  = azurerm_resource_group.main.name
  included_event_types = ["Microsoft.Storage.BlobCreated"]

  subject_filter {
    subject_begins_with = "/blobServices/default/containers/uploads/blobs/"
    subject_ends_with   = ".csv"
  }

  storage_queue_endpoint {
    storage_account_id = azurerm_storage_account.data.id
    queue_name         = azurerm_storage_queue.racecard_uploads.name
  }
}

resource "azurerm_role_assignment" "workload_blob_owner" {
  scope                = azurerm_storage_account.data.id
  role_definition_name = "Storage Blob Data Owner"
  principal_id         = azurerm_user_assigned_identity.workload.principal_id
}

resource "azurerm_role_assignment" "workload_blob_delegator" {
  scope                = azurerm_storage_account.data.id
  role_definition_name = "Storage Blob Delegator"
  principal_id         = azurerm_user_assigned_identity.workload.principal_id
}

resource "azurerm_role_assignment" "workload_queue_contributor" {
  scope                = azurerm_storage_account.data.id
  role_definition_name = "Storage Queue Data Contributor"
  principal_id         = azurerm_user_assigned_identity.workload.principal_id
}

resource "azurerm_role_assignment" "workload_storage_contributor" {
  scope                = azurerm_storage_account.data.id
  role_definition_name = "Storage Account Contributor"
  principal_id         = azurerm_user_assigned_identity.workload.principal_id
}

# Backend API on Container Apps (Consumption, scale to zero)
resource "azurerm_log_analytics_workspace" "main" {
  name                = "law-${var.project_prefix}-${var.unique_suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
}

resource "azurerm_container_app_environment" "main" {
  name                       = "cae-${var.project_prefix}-${var.unique_suffix}"
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id
}

resource "azurerm_container_app" "api" {
  name                         = "ca-${var.project_prefix}-api"
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.workload.id]
  }

  secret {
    name                = "gcp-firestore-sa-json"
    key_vault_secret_id = azurerm_key_vault_secret.gcp_firestore_sa_json.versionless_id
    identity            = azurerm_user_assigned_identity.workload.id
  }

  template {
    min_replicas = 0
    max_replicas = 2

    container {
      name   = "api"
      image  = var.backend_image
      cpu    = 0.25
      memory = "0.5Gi"

      env {
        name  = "ENTRA_TENANT_ID"
        value = var.entra_tenant_id
      }
      env {
        name  = "ENTRA_CLIENT_ID"
        value = var.entra_client_id
      }
      env {
        name  = "GCP_PROJECT_ID"
        value = var.gcp_project_id
      }
      env {
        name  = "AZURE_STORAGE_ACCOUNT_NAME"
        value = azurerm_storage_account.data.name
      }
      env {
        name  = "AZURE_STORAGE_CONTAINER"
        value = azurerm_storage_container.uploads.name
      }
      env {
        name  = "AZURE_CLIENT_ID"
        value = azurerm_user_assigned_identity.workload.client_id
      }
      env {
        name  = "CORS_ORIGINS"
        value = local.cors_origins
      }
      env {
        name        = "GCP_FIRESTORE_SA_JSON"
        secret_name = "gcp-firestore-sa-json"
      }
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8000
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  depends_on = [
    azurerm_role_assignment.workload_kv_user,
    azurerm_key_vault_secret.gcp_firestore_sa_json,
  ]
}

# Event-driven Azure Functions processor on Container Apps (scales 0 -> 1 via Event Grid + Queue)
resource "azurerm_container_app" "processor" {
  name                         = "func-${var.project_prefix}-${var.unique_suffix}"
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.workload.id]
  }

  secret {
    name                = "gcp-firestore-sa-json"
    key_vault_secret_id = azurerm_key_vault_secret.gcp_firestore_sa_json.versionless_id
    identity            = azurerm_user_assigned_identity.workload.id
  }

  secret {
    name                = "analysis-signing-key"
    key_vault_secret_id = azurerm_key_vault_secret.analysis_signing_key.versionless_id
    identity            = azurerm_user_assigned_identity.workload.id
  }

  secret {
    name                = "storage-connection-string"
    key_vault_secret_id = azurerm_key_vault_secret.storage_connection_string.versionless_id
    identity            = azurerm_user_assigned_identity.workload.id
  }

  template {
    min_replicas = 0
    max_replicas = 2

    azure_queue_scale_rule {
      name         = "racecard-uploads-queue"
      queue_name   = azurerm_storage_queue.racecard_uploads.name
      queue_length = 1

      authentication {
        secret_name       = "storage-connection-string"
        trigger_parameter = "connection"
      }
    }

    container {
      name   = "processor"
      image  = var.function_image
      cpu    = 0.25
      memory = "0.5Gi"

      env {
        name  = "FUNCTIONS_WORKER_RUNTIME"
        value = "python"
      }
      env {
        name  = "AzureWebJobsFeatureFlags"
        value = "EnableWorkerIndexing"
      }
      env {
        name        = "AzureWebJobsStorage"
        secret_name = "storage-connection-string"
      }
      env {
        name  = "AZURE_STORAGE_ACCOUNT_NAME"
        value = azurerm_storage_account.data.name
      }
      env {
        name  = "AZURE_STORAGE_CONTAINER"
        value = azurerm_storage_container.uploads.name
      }
      env {
        name  = "AZURE_CLIENT_ID"
        value = azurerm_user_assigned_identity.workload.client_id
      }
      env {
        name  = "GCP_PROJECT_ID"
        value = var.gcp_project_id
      }
      env {
        name        = "GCP_FIRESTORE_SA_JSON"
        secret_name = "gcp-firestore-sa-json"
      }
      env {
        name        = "ANALYSIS_SIGNING_KEY"
        secret_name = "analysis-signing-key"
      }
    }
  }

  depends_on = [
    azurerm_role_assignment.workload_kv_user,
    azurerm_role_assignment.workload_blob_owner,
    azurerm_role_assignment.workload_queue_contributor,
    azurerm_key_vault_secret.gcp_firestore_sa_json,
    azurerm_key_vault_secret.analysis_signing_key,
    azurerm_key_vault_secret.storage_connection_string,
  ]
}

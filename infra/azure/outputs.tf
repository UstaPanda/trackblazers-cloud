output "resource_group_name" {
  value = azurerm_resource_group.main.name
}

output "api_url" {
  value = "https://${azurerm_container_app.api.ingress[0].fqdn}"
}

output "container_app_name" {
  value = azurerm_container_app.api.name
}

output "function_app_name" {
  value = azurerm_linux_function_app.processor.name
}

output "key_vault_name" {
  value = azurerm_key_vault.main.name
}

output "storage_account_name" {
  value = azurerm_storage_account.data.name
}

output "workload_identity_client_id" {
  value = azurerm_user_assigned_identity.workload.client_id
}

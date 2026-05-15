# Log Analytics workspace + Container Insights solution.
# AKS sends its diagnostic stream here; Prometheus metrics flow to Azure
# Monitor managed Prometheus (configured at AKS-level, not here).

resource "azurerm_log_analytics_workspace" "this" {
  name                = "law-platform-${var.env}-${var.region_short}"
  location            = var.location
  resource_group_name = var.resource_group_name
  sku                 = "PerGB2018"
  retention_in_days   = var.env == "prod" ? 90 : 30
  daily_quota_gb      = var.env == "prod" ? 10 : 1

  tags = var.tags
}

resource "azurerm_log_analytics_solution" "container_insights" {
  solution_name         = "ContainerInsights"
  location              = var.location
  resource_group_name   = var.resource_group_name
  workspace_resource_id = azurerm_log_analytics_workspace.this.id
  workspace_name        = azurerm_log_analytics_workspace.this.name

  plan {
    publisher = "Microsoft"
    product   = "OMSGallery/ContainerInsights"
  }
}

# Diagnostic settings for the platform RG sub-resources flow to this workspace.
# Each module sets its own diagnostic_setting referencing this workspace ID.

# AKS cluster, two node pools (system + app), workload identity, and the
# Azure Key Vault Secrets Provider add-on. Compatible with Pod Security
# Standards "restricted" because we never enable host networking / privileged
# pods and the node images are the standard ones.

resource "azurerm_kubernetes_cluster" "this" {
  name                              = "aks-platform-${var.env}"
  location                          = var.location
  resource_group_name               = var.resource_group_name
  dns_prefix                        = "aks-platform-${var.env}"
  kubernetes_version                = var.kubernetes_version
  role_based_access_control_enabled = true
  oidc_issuer_enabled               = true
  workload_identity_enabled         = true
  azure_policy_enabled              = true
  local_account_disabled            = true
  sku_tier                          = var.sku_tier
  private_cluster_enabled           = var.private_cluster

  default_node_pool {
    name                         = "system"
    vm_size                      = var.system_pool.vm_size
    vnet_subnet_id               = var.subnet_system_id
    node_count                   = var.system_pool.node_count
    auto_scaling_enabled         = true
    min_count                    = var.system_pool.min_count
    max_count                    = var.system_pool.max_count
    only_critical_addons_enabled = true
    type                         = "VirtualMachineScaleSets"
    orchestrator_version         = var.kubernetes_version
    os_disk_type                 = "Ephemeral"
    upgrade_settings {
      max_surge = "33%"
    }
  }

  identity {
    type = "SystemAssigned"
  }

  network_profile {
    network_plugin    = "azure"
    network_policy    = "cilium"
    network_data_plane = "cilium"
    load_balancer_sku = "standard"
    outbound_type     = "loadBalancer"
    service_cidr      = "10.250.0.0/16"
    dns_service_ip    = "10.250.0.10"
  }

  azure_active_directory_role_based_access_control {
    azure_rbac_enabled     = true
    admin_group_object_ids = var.admin_aad_group_ids
    tenant_id              = var.tenant_id
  }

  key_vault_secrets_provider {
    secret_rotation_enabled  = true
    secret_rotation_interval = "5m"
  }

  monitor_metrics {
    annotations_allowed = "kubernetes.io/*"
    labels_allowed      = "app.kubernetes.io/*"
  }

  oms_agent {
    log_analytics_workspace_id      = var.log_analytics_workspace_id
    msi_auth_for_monitoring_enabled = true
  }

  microsoft_defender {
    log_analytics_workspace_id = var.log_analytics_workspace_id
  }

  auto_scaler_profile {
    balance_similar_node_groups = true
    expander                    = "priority"
    scale_down_unneeded         = "10m"
    scale_down_utilization_threshold = "0.5"
  }

  maintenance_window_auto_upgrade {
    frequency   = "Weekly"
    interval    = 1
    duration    = 4
    day_of_week = "Sunday"
    start_time  = "03:00"
    utc_offset  = "+00:00"
  }

  tags = var.tags
}

# Application node pool — larger machines, where pods land.
resource "azurerm_kubernetes_cluster_node_pool" "app" {
  name                  = "app"
  kubernetes_cluster_id = azurerm_kubernetes_cluster.this.id
  vm_size               = var.app_pool.vm_size
  vnet_subnet_id        = var.subnet_app_id
  auto_scaling_enabled  = true
  min_count             = var.app_pool.min_count
  max_count             = var.app_pool.max_count
  node_count            = var.app_pool.node_count
  os_disk_type          = "Ephemeral"
  orchestrator_version  = var.kubernetes_version

  upgrade_settings {
    max_surge = "33%"
  }

  tags = var.tags
}

# Grant kubelet pull permission on the platform ACR (passed in).
resource "azurerm_role_assignment" "kubelet_acr_pull" {
  count                = var.acr_id == "" ? 0 : 1
  scope                = var.acr_id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_kubernetes_cluster.this.kubelet_identity[0].object_id
}

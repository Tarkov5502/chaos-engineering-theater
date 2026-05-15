# VNet + subnets + NSGs.
#
# Layout (CIDR /22 = 1024 addresses, plenty of headroom):
#   10.x.0.0/24    aks-system     — AKS system node pool, control-plane bits
#   10.x.1.0/23    aks-app        — AKS app node pool (large; pods land here)
#   10.x.4.0/27    pgsql          — delegated to Microsoft.DBforPostgreSQL
#   10.x.4.32/27   redis          — Azure Cache for Redis
#   10.x.5.0/26    pe             — private endpoints (ACR, Key Vault, etc.)

resource "azurerm_resource_group" "this" {
  name     = "rg-platform-${var.env}-${var.region_short}"
  location = var.location
  tags     = var.tags
}

resource "azurerm_virtual_network" "this" {
  name                = "vnet-platform-${var.env}"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  address_space       = [var.vnet_cidr]
  tags                = var.tags
}

resource "azurerm_subnet" "aks_system" {
  name                 = "snet-aks-system"
  resource_group_name  = azurerm_resource_group.this.name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [cidrsubnet(var.vnet_cidr, 6, 0)]
  service_endpoints    = ["Microsoft.ContainerRegistry", "Microsoft.KeyVault", "Microsoft.ServiceBus"]
}

resource "azurerm_subnet" "aks_app" {
  name                 = "snet-aks-app"
  resource_group_name  = azurerm_resource_group.this.name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [cidrsubnet(var.vnet_cidr, 5, 1)]
  service_endpoints    = ["Microsoft.ContainerRegistry", "Microsoft.KeyVault", "Microsoft.ServiceBus"]
}

resource "azurerm_subnet" "postgres" {
  name                 = "snet-pgsql"
  resource_group_name  = azurerm_resource_group.this.name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [cidrsubnet(var.vnet_cidr, 9, 32)]

  delegation {
    name = "fs"
    service_delegation {
      name    = "Microsoft.DBforPostgreSQL/flexibleServers"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

resource "azurerm_subnet" "redis" {
  name                 = "snet-redis"
  resource_group_name  = azurerm_resource_group.this.name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [cidrsubnet(var.vnet_cidr, 9, 33)]
}

resource "azurerm_subnet" "private_endpoints" {
  name                 = "snet-pe"
  resource_group_name  = azurerm_resource_group.this.name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [cidrsubnet(var.vnet_cidr, 8, 20)]

  private_endpoint_network_policies = "Disabled"
}

# NSG for the AKS app subnet — deny everything inbound by default, the
# AKS LoadBalancer / ingress controller add the specific allows they need.
resource "azurerm_network_security_group" "aks_app" {
  name                = "nsg-aks-app"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  tags                = var.tags

  security_rule {
    name                       = "deny-all-inbound"
    priority                   = 4096
    direction                  = "Inbound"
    access                     = "Deny"
    protocol                   = "*"
    source_port_range          = "*"
    destination_port_range     = "*"
    source_address_prefix      = "*"
    destination_address_prefix = "*"
  }
}

resource "azurerm_subnet_network_security_group_association" "aks_app" {
  subnet_id                 = azurerm_subnet.aks_app.id
  network_security_group_id = azurerm_network_security_group.aks_app.id
}

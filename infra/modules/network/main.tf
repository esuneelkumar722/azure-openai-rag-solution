# ─────────────────────────────────────────────────────────────────────────────
# Virtual Network + Private Endpoints
#
# Isolates Azure PaaS services from the public internet by routing traffic
# through private endpoints inside a VNet. Container Apps communicates with
# OpenAI, Search, Storage, etc. over private IPs instead of public endpoints.
#
# Architecture:
#   VNet 10.0.0.0/16
#   ├── snet-container-apps   10.0.0.0/23  (Container Apps Environment)
#   └── snet-private-endpoints 10.0.2.0/24 (all private endpoints)
# ─────────────────────────────────────────────────────────────────────────────

resource "azurerm_virtual_network" "main" {
  name                = var.vnet_name
  location            = var.location
  resource_group_name = var.resource_group_name
  address_space       = ["10.0.0.0/16"]
  tags                = var.tags
}

resource "azurerm_subnet" "container_apps" {
  name                 = "snet-container-apps"
  resource_group_name  = var.resource_group_name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = ["10.0.0.0/23"]

  delegation {
    name = "container-apps"
    service_delegation {
      name = "Microsoft.App/environments"
      actions = [
        "Microsoft.Network/virtualNetworks/subnets/join/action",
      ]
    }
  }
}

resource "azurerm_subnet" "private_endpoints" {
  name                 = "snet-private-endpoints"
  resource_group_name  = var.resource_group_name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = ["10.0.2.0/24"]
}

# ─────────────────────────────────────────────────────────────────────────────
# Private DNS zones — one per service type.
# Linked to the VNet so DNS queries resolve to private IPs.
# ─────────────────────────────────────────────────────────────────────────────

locals {
  dns_zones = {
    openai  = "privatelink.openai.azure.com"
    search  = "privatelink.search.windows.net"
    storage = "privatelink.blob.core.windows.net"
  }
}

resource "azurerm_private_dns_zone" "zones" {
  for_each            = local.dns_zones
  name                = each.value
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "links" {
  for_each              = local.dns_zones
  name                  = "link-${each.key}"
  resource_group_name   = var.resource_group_name
  private_dns_zone_name = azurerm_private_dns_zone.zones[each.key].name
  virtual_network_id    = azurerm_virtual_network.main.id
}

# ─────────────────────────────────────────────────────────────────────────────
# Private Endpoints — one per service
# ─────────────────────────────────────────────────────────────────────────────

resource "azurerm_private_endpoint" "openai" {
  name                = "pe-openai"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = azurerm_subnet.private_endpoints.id
  tags                = var.tags

  private_service_connection {
    name                           = "psc-openai"
    private_connection_resource_id = var.openai_account_id
    is_manual_connection           = false
    subresource_names              = ["account"]
  }

  private_dns_zone_group {
    name                 = "openai-dns"
    private_dns_zone_ids = [azurerm_private_dns_zone.zones["openai"].id]
  }
}

resource "azurerm_private_endpoint" "search" {
  name                = "pe-search"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = azurerm_subnet.private_endpoints.id
  tags                = var.tags

  private_service_connection {
    name                           = "psc-search"
    private_connection_resource_id = var.search_service_id
    is_manual_connection           = false
    subresource_names              = ["searchService"]
  }

  private_dns_zone_group {
    name                 = "search-dns"
    private_dns_zone_ids = [azurerm_private_dns_zone.zones["search"].id]
  }
}

resource "azurerm_private_endpoint" "storage" {
  name                = "pe-storage"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = azurerm_subnet.private_endpoints.id
  tags                = var.tags

  private_service_connection {
    name                           = "psc-storage"
    private_connection_resource_id = var.storage_account_id
    is_manual_connection           = false
    subresource_names              = ["blob"]
  }

  private_dns_zone_group {
    name                 = "storage-dns"
    private_dns_zone_ids = [azurerm_private_dns_zone.zones["storage"].id]
  }
}

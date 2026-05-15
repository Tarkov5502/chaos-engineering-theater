terraform {
  backend "azurerm" {
    resource_group_name  = "rg-platform-tfstate-eus"
    storage_account_name = "stplatformeus<bootstrap-suffix>"
    container_name       = "tfstate"
    key                  = "prod.tfstate"
    use_oidc             = true
  }
}

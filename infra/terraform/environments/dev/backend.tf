# Backend config. Values come from bootstrap module outputs.
# Run once: `terraform init -backend-config=backend.config` after pasting
# the bootstrap outputs into backend.config (gitignored).
terraform {
  backend "azurerm" {
    resource_group_name  = "rg-platform-tfstate-eus"
    storage_account_name = "stplatformeus<bootstrap-suffix>"
    container_name       = "tfstate"
    key                  = "dev.tfstate"
    use_oidc             = true
  }
}

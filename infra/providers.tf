terraform {
  required_version = ">= 1.9.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
    # azapi is the official HashiCorp provider for Azure REST APIs not yet wrapped
    # by azurerm. Used here solely for the AI Foundry Hub OpenAI connection resource,
    # which azurerm 4.x does not expose natively.
    azapi = {
      source  = "azure/azapi"
      version = "~> 2.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # Remote state in Azure Blob Storage — shared between local dev and CI.
  # Stored in rg-aoairag-bootstrap (dedicated meta-infrastructure resource group).
  # This resource group is created ONCE by the bootstrap script and is NEVER
  # managed or destroyed by Terraform — it survives terraform destroy.
  backend "azurerm" {
    resource_group_name  = "rg-aoairag-bootstrap"  # ← Replace with your bootstrap RG name
    storage_account_name = "staoairagdev5vqomw"    # ← Replace with your unique storage account name (run bootstrap script first)
    container_name       = "tfstate"
    key                  = "aoairag.tfstate"
    use_azuread_auth     = true
  }
}

provider "azurerm" {
  features {
    cognitive_account {
      # Ensures soft-deleted OpenAI/Doc Intel resources are purged on destroy,
      # so re-running terraform apply in the same region doesn't hit naming conflicts.
      purge_soft_delete_on_destroy = true
    }
    resource_group {
      # true guards against accidental terraform destroy on a live environment.
      # To destroy intentionally, set this to false in a local override or pass
      # -var flag — the explicit step prevents silent data loss.
      prevent_deletion_if_contains_resources = true
    }
  }
}

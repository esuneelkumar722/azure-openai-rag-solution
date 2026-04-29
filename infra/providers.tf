terraform {
  required_version = ">= 1.9.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # Remote state in Azure Blob Storage — shared between local dev and CI.
  # State lives in the same storage account as app blobs (tfstate container).
  # After terraform destroy, this account is gone — recreate it manually
  # before re-running terraform init (see README / recreate workflow).
  backend "azurerm" {
    resource_group_name  = "rg-aoairag-dev"
    storage_account_name = "staoairagdev5vqomw"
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
      prevent_deletion_if_contains_resources = false
    }
  }
}

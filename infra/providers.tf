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

  # Uncomment and fill in to use Azure Storage for remote state.
  # This is recommended before sharing the repo or deploying to production.
  #
  # backend "azurerm" {
  #   resource_group_name  = "rg-tfstate"
  #   storage_account_name = "stterraformstate"
  #   container_name       = "tfstate"
  #   key                  = "azure-openai-rag.tfstate"
  # }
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

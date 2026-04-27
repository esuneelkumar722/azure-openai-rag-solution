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

  # Remote state storage in Azure Blob Storage.
  #
  # WHY REMOTE STATE IS REQUIRED:
  #   Without remote state, Terraform stores state only on the machine that runs it.
  #   When GitHub Actions runs terraform apply on a clean Ubuntu runner:
  #     - The runner has NO state file
  #     - Terraform treats all 37 resources as "new" and tries to create them
  #     - Every resource already exists in Azure → conflict errors
  #     - random_string.token generates a NEW value → all resource names change
  #   Remote state solves this: both local and CI read/write the same state file.
  #
  # STORAGE ACCOUNT CHOICE:
  #   The state is stored in the same storage account as the application blobs
  #   (staoairagdev494b45) in a separate "tfstate" container.
  #   Both the developer account and the managed identity already have
  #   Storage Blob Data Contributor on this account (assigned by Terraform itself),
  #   so no additional RBAC setup is needed.
  #
  # AUTHENTICATION:
  #   use_azuread_auth = true means Terraform uses Azure AD credentials (not a
  #   storage key) to access the state blob.
  #   - Locally:     uses your az login session (az account show to verify)
  #   - GitHub Actions: uses the OIDC managed identity (azure/login@v2 step)
  #
  # NOTE: If you run terraform destroy, the state container and its contents
  #   will be deleted along with the storage account. Before destroying, back up
  #   the state: az storage blob download --container-name tfstate
  #     --name aoairag.tfstate --file aoairag.tfstate.backup
  #     --account-name staoairagdev494b45 --auth-mode login
  backend "azurerm" {
    resource_group_name  = "rg-aoairag-dev"
    storage_account_name = "staoairagdev494b45"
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

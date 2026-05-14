variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "storage_account_name" { type = string }
variable "documents_container_name" { type = string }
variable "images_container_name" { type = string }
variable "tags" { type = map(string) }

variable "replication_type" {
  type        = string
  default     = "LRS"
  description = "Storage replication type. LRS for dev, ZRS for production zone redundancy."
}

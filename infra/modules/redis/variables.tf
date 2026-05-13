variable "redis_name" {
  type        = string
  description = "Globally unique name for the Azure Cache for Redis resource."
}

variable "resource_group_name" {
  type = string
}

variable "location" {
  type = string
}

variable "tags" {
  type    = map(string)
  default = {}
}

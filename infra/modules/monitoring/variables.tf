variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "log_analytics_name" { type = string }
variable "app_insights_name" { type = string }
variable "use_application_insights" { type = bool }
variable "tags" { type = map(string) }

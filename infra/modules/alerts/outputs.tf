output "action_group_id" {
  value       = azurerm_monitor_action_group.main.id
  description = "Resource ID of the action group — useful when wiring custom alerts outside this module."
}

# Speech Module

Creates an Azure Speech Services account for text-to-speech and speech-to-text features.

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_cognitive_account` | Speech Services (kind: `SpeechServices`, SKU: S0) |

## Variables

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `resource_group_name` | `string` | — | Resource group name |
| `location` | `string` | — | Azure region |
| `account_name` | `string` | — | Account name |
| `tags` | `map(string)` | — | Resource tags |

## Outputs

| Name | Description |
|------|-------------|
| `endpoint` | Cognitive Services endpoint for token issuance |
| `account_id` | Resource ID |
| `region` | Location (used to build regional TTS REST endpoint) |

## Notes

- Custom subdomain required for Entra ID token authentication
- Region output is needed because TTS uses `https://<region>.tts.speech.microsoft.com`
- Provisioned only when `use_speech_input = true` or `use_speech_output = true`
- The application pre-warms speech tokens at startup to avoid 3-4s cold start on first TTS request

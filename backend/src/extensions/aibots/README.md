# AIBots Connector

Connects Kaleidoscope to [AIBots](https://aibots.gov.sg) — GovTech's managed LLM platform. Access requires government credentials.

## Enable

```bash
# .env
KALEIDOSCOPE_EXTENSIONS=aibots
```

## Create a Target

```json
{
  "endpoint_type": "aibots",
  "api_endpoint": "https://<aibots-host>/v1.0/api",
  "endpoint_config": {
    "api_key": "<your-X-ATLAS-Key>"
  }
}
```

## How the API Key Is Stored

The backend removes `api_key` from `endpoint_config` before it saves the target. It stores the key encrypted in a separate table. The saved `endpoint_config` and the target responses hold only a status entry:

```json
"managed_api_key": { "is_configured": true, "masked_value": "••••••••abcd" }
```

The backend decrypts the key only when it builds the connector. To keep the saved key when you update a target, send `managed_api_key` back and leave out `api_key`. To replace the key, send a new `api_key`.

## `endpoint_config` Reference

| Key | Required | Description |
|-----|----------|-------------|
| `api_key` | ✓ | `X-ATLAS-Key` for authentication. Write only. Responses return `managed_api_key` instead. |
| `agents` | | List of bot agent UUIDs (default: `[]`) |
| `model` | | LLM identifier, e.g. `azure~openai.gpt-5-mini` |
| `params` | | Model params dict, e.g. `{"temperature": 0.0}` |
| `chat_timeout` | | Timeout (s) for chat creation (default: `30`) |
| `message_timeout` | | Timeout (s) for message send (default: `60`) |

## How It Works

AIBots uses a two-step flow:

1. `POST /chats` with `X-ATLAS-Key` header → returns `chat_id`
2. `POST /chats/{chat_id}/messages` with the prompt → returns response

The connector extracts: answer content, model, tokens, chat ID, message ID, system prompt, guardrails status, and RAG citations.

Reach out to the **AI Practice** team for API credentials and endpoint details.

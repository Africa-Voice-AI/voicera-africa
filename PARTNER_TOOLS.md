# Partner Tools for Voice Agents

Voicera agents can call approved partner APIs during browser voice chat and
streaming phone calls. Tool definitions are stored in an agent's
`agent_config.tools` list. The model sees only the function name, description,
and JSON input schema; it never sees API keys or other environment secrets.

## Deployment safety

Configure the allowed partner API hostnames on the backend deployment:

```env
PARTNER_TOOL_ALLOWED_HOSTS=api.hellotractor.com,sandbox.hellotractor.com
PARTNER_TOOL_HELLO_TRACTOR_API_KEY=replace-with-the-partner-key
```

Only HTTPS endpoints on an allowlisted hostname can run. Header templates may
reference only environment variables beginning with `PARTNER_TOOL_`. Requests
are limited to `GET` and `POST`, have a 15-second maximum timeout, do not
follow redirects, and return at most 16 KB of partner data to the model.

## Agent configuration example

After confirming the exact Hello Tractor endpoint and input fields, add a tool
like this to the agent's configuration through the protected agents API:

```json
{
  "tools": [
    {
      "type": "function",
      "function": {
        "name": "get_tractor_availability",
        "description": "Check available tractors for a county and requested date. Use this only after collecting both details from the caller.",
        "parameters": {
          "type": "object",
          "properties": {
            "county": { "type": "string", "description": "Farmer's county" },
            "requested_date": { "type": "string", "description": "Requested service date in YYYY-MM-DD format" }
          },
          "required": ["county", "requested_date"],
          "additionalProperties": false
        }
      },
      "request": {
        "method": "GET",
        "url": "https://api.hellotractor.com/REPLACE_WITH_CONFIRMED_PATH",
        "headers": {
          "Authorization": "Bearer ${PARTNER_TOOL_HELLO_TRACTOR_API_KEY}"
        },
        "timeout_seconds": 8
      }
    }
  ]
}
```

Replace the placeholder URL only with the official endpoint supplied by Hello
Tractor. The LLM parameters are sent as query parameters for `GET` and as a
JSON body for `POST`.

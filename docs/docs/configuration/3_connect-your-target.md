---
sidebar_position: 3
title: Connect Your Target
---

# Connecting Your AI Application

A **target** is the AI application you want to evaluate. It can be a chatbot, a RAG system, a customer service agent, or any service that takes an input and produces an outcome.

## Target Details

When you create a target, you provide:

| Field | Required | Description |
|-------|----------|-------------|
| **Name** | Yes | A label for this target, such as the application or bot name |
| **Agency** | No | The team or organisation that owns it |
| **Purpose** | No | What the application is meant to help users do |
| **Target users** | No | Who the application serves |

These details help Kaleidoscope generate more relevant personas and test inputs for your evaluation.

## Configuring the Endpoint

Kaleidoscope calls your target's API during evaluation. You need to provide:

1. **API Endpoint** - the URL Kaleidoscope sends inputs to (e.g. `https://my-bot.example.com/chat`)
2. **Connector Type** - how to communicate with the endpoint. The built-in **HTTP** connector works for most REST APIs.
3. **Body Template** - the JSON request body. Use `{{prompt}}` as a placeholder for where the input should go (defaults to `{"prompt": "{{prompt}}"}`).

### Authentication

If your endpoint requires an API key, Kaleidoscope supports three presets:

- **Bearer** - sends `Authorization: Bearer <secret>`
- **x-api-key** - sends `x-api-key: <secret>`
- **api-key** - sends `api-key: <secret>`

Secrets are encrypted at rest and masked in the UI after saving.

Kaleidoscope sends a saved secret only to the scheme, host, and port of the saved endpoint. If you change the endpoint to a different host, port, or scheme, enter the secret again. If you change only the path, Kaleidoscope keeps the saved secret.

### Allowed Endpoint Addresses

The endpoint URL must start with `http://` or `https://`. Before each call, Kaleidoscope looks up the host name and checks every address that it returns. The call goes to the address that passed the check.

By default, Kaleidoscope refuses endpoints that use these addresses:

- Loopback addresses, such as `localhost`, `127.0.0.1`, and `::1`
- Private network addresses, such as `10.x.x.x`, `172.16.x.x` to `172.31.x.x`, `192.168.x.x`, and IPv6 unique local addresses (`fc00::/7`)
- Link-local addresses (`169.254.0.0/16` and `fe80::/10`), which include cloud metadata services
- Unspecified, shared, multicast, and other reserved addresses

If you save or test an endpoint that uses one of these addresses, you get a `400` error that explains the problem. To call a target on your own machine or on a private network, set `ALLOW_PRIVATE_TARGETS=true`. See [Environment Variables](./2_environment-variables.md#private-target-addresses).

If the backend has an `HTTPS_PROXY`, `HTTP_PROXY` or `ALL_PROXY` setting, target calls go through that proxy, except for hosts in `NO_PROXY`. The backend still resolves the host and checks every address first, so it needs working DNS. The proxy then connects by host name.

Kaleidoscope does not follow redirects from the target. Each call has these limits:

- The connector `timeout` is clamped to between 1 and 120 seconds. The default is 60 seconds. The timeout is also the total time allowed for the call.
- The response body can be at most 5 MB.

## Testing Your Connection

Start by clicking **Probe Endpoint** to send a test input and inspect the raw response from your target, with its status code and JSON body. If the target returns an error, the probe shows the status code and the first 4000 characters of the error body. This helps you understand the shape of the response so you can define your extraction paths.

Once you can see your target's response structure, you need to tell Kaleidoscope where to find the outputs using dot-notation paths:

- **Response Content Path** - where to find the actual output text. For example, if your target returns `{"choices": [{"message": {"content": "Hello!"}}]}`, the path would be `choices.0.message.content`.
- **Retrieved Context Path** - (optional) where to find retrieved documents, if your target is a RAG system. This grounding context is used during claim-based accuracy scoring to verify whether the target's claims are supported by its sources.

Once your response paths are configured, use **Test Connection** to verify the full pipeline end-to-end. This sends a sample input, extracts the output using your configured paths, and confirms everything works.

## Knowledge Base

Optionally upload documents (PDF, DOCX, TXT, or Markdown) that describe what your application should know. Kaleidoscope uses these to:

- Generate in-scope and out-of-scope test inputs
- Evaluate accuracy claims against source material
- Provide context to judges during claim-based scoring

Each document can be up to 25 MB. A PDF can have up to 500 pages, and the text taken from one document can be up to 5 million characters. Kaleidoscope checks that the file content matches its type, so a file named `.pdf` must be a real PDF. A DOCX file can expand to at most 30 MB, and each XML part inside it can expand to at most 5 MB. Kaleidoscope rejects a file that is over these limits.

## What's Next

Before creating a target, make sure you have configured at least one [LLM Provider](./1_providers.md). Kaleidoscope uses provider models to generate evaluation inputs, run judges, and create the default rubrics and judges for a new target.

:::info For developers
Kaleidoscope supports custom connectors via an extension system. Set the `KALEIDOSCOPE_EXTENSIONS` environment variable (comma-separated) to load additional connector types at startup. Each extension registers itself with the connector registry and appears as an option in the UI. The [extensions README](https://github.com/govtech-responsibleai/kaleidoscope/tree/main/backend/src/extensions) shows how to write a custom connector.
:::

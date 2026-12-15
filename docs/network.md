---
title: Network and firewall
description: Every address Murmury connects to, when and why, and how to keep it inside the company.
---

# Network and firewall

Murmury connects only to the services you choose. This page lists every connection, so a network team can
allow exactly what is needed.

## Connections

| Address | When | What is sent | Can be turned off |
|---|---|---|---|
| The AI service you chose (see [AI services](ai-services.md#supported-services)) | During a call, for each line the other side says; when you list models | The line, the last answers, the call material | Use a model on the computer |
| Your own model server | Same, when you use it | Same | |
| Your MCP servers | Before a call, and when you press Check on the Sources page | The requests each server needs | Add no sources |
| The sign-in server of an MCP server | When you press Sign in, and when a token is refreshed | The OAuth requests | |
| `huggingface.co` and its download hosts | The first time you press Start Listening, once | Nothing but the download request | Pre-load the model (see below) |
| `murmury.pages.dev/models.json` | At most once a day, to suggest a model | Nothing but the request | `block_outside_requests: true` |
| A source's website (`/favicon.ico`) | Once, to show a source's icon on the Sources page | Nothing but the request | `block_outside_requests: true` |

Murmury has no telemetry, no analytics and no account. It does not contact Murmury's website for anything
else.

## Local connections

| Address | What it is |
|---|---|
| `localhost:11434`, `localhost:1234` | Ollama and LM Studio, when you use them |
| `127.0.0.1:<random port>/callback` | The sign-in answer from your browser, while you sign in to an MCP server |
| `127.0.0.1:47811` | Murmury's own MCP server, only when you turn on [Other apps follow the call](mcp-server.md) |

Murmury's MCP server listens on `127.0.0.1` only and refuses requests whose Host or Origin is not this
computer, so other computers and web pages cannot reach it.

## Keep everything inside the company

1. Use [your own model server](own-model-server.md) or a model on each computer.
2. Set `block_outside_requests: true` in the [managed settings](managed-settings.md) (the default when a managed
   configuration exists).
3. List only internal MCP servers in `mcp_servers`.
4. Provide the speech model without a download (below).

## The speech model

The speech model is downloaded once per computer from Hugging Face, into the user's Hugging Face cache
(`~/.cache/huggingface/hub` by default):

| System | Model | Size |
|---|---|---|
| macOS | `mlx-community/whisper-large-v3-turbo` | about 1.6 GB |
| Windows, Linux | Whisper `small` for faster-whisper | about 460 MB |

To avoid the download, copy a populated cache to each computer, or point the `HF_HUB_CACHE` environment
variable at a shared read-only copy. To use an internal mirror, set `HF_ENDPOINT` to its address. These are
standard Hugging Face settings.

## Proxies and certificates

Murmury's connections honour the standard `HTTPS_PROXY`, `HTTP_PROXY` and `NO_PROXY` environment variables. For
a proxy or server with an internal certificate, set `ca_bundle` in the managed settings. See
[An internal certificate](own-model-server.md#an-internal-certificate).

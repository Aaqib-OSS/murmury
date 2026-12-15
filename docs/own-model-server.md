---
title: Your own model server
description: Point Murmury at a model your company runs, with vLLM, TGI, LiteLLM, Ollama or any OpenAI-compatible server, and fix it for everyone.
---

# Your own model server

A company that runs its own model can keep every question and every document on its own machines. Murmury
works with any server that speaks the OpenAI chat format (`POST /v1/chat/completions`, and `GET /v1/models`
for the model list).

## Servers that work

| Server | Notes |
|---|---|
| [vLLM](https://docs.vllm.ai) | `vllm serve <model>` exposes the OpenAI API. Set `--max-model-len` long enough for your documents. |
| [Text Generation Inference](https://huggingface.co/docs/text-generation-inference) | Use its OpenAI-compatible Messages API. |
| [LiteLLM](https://docs.litellm.ai) proxy | Puts one address and one key in front of several providers or deployments, with budgets and logs. |
| [Ollama](https://ollama.com) | On a shared machine; put it behind a server that asks for a token. See [Local models](local-models.md). |
| Azure OpenAI, AWS, Google Cloud | Through a gateway that speaks the OpenAI chat format, such as LiteLLM. |

## Connect one computer

1. Pick **Your own server · OpenAI-compatible**.
2. Enter the server's address, like `https://llm.example.com/v1`, and press Return.
3. If the server asks for a key or token, press **Add key**. It is kept in the credential store. It can also
   come from the `MURMURY_CUSTOM_API_KEY` environment variable.
4. Pick the model from the list the server returns.

Transcription stays on the computer; only the question text, the last answers and the call material go to the
server.

## Fix it for everyone

With [managed settings](managed-settings.md), every computer uses your server and nobody can change it:

```json
{
  "provider": "custom",
  "address": "https://llm.example.com/v1",
  "model": "qwen3-32b",
  "ca_bundle": "/Library/Application Support/Murmury/company-ca.pem",
  "locked": true,
  "block_outside_requests": true
}
```

The setup screen then offers only that server, its address cannot be changed, and Murmury sends no request to
its own website. A file that exists but cannot be read stops every AI service instead of falling back to a
cloud one.

## An internal certificate

If the server uses a certificate from your company's own certificate authority, set `ca_bundle` to a PEM file
with that authority. Murmury checks that the file exists and uses it for its HTTPS connections
(`SSL_CERT_FILE` and `REQUESTS_CA_BUNDLE`).

> **Warning:** The file replaces the default list of trusted authorities for Murmury. If Murmury also reaches
> public services (a cloud MCP server, the speech model download), put the public roots in the same file, or
> those connections fail.

## Sizing

- **Context length.** All the call material goes with every question. Give the server a context of at least
  32k tokens; long document sets need more.
- **Latency.** Answers stream, so the time to the first token matters most. Murmury sends the material at the
  start of the message, so servers with prefix caching (vLLM's automatic prefix caching, for example) answer
  later questions faster.
- **Load.** Each person on a call sends one request per line the other side says, and drops those that are
  not questions. Plan for a few requests a minute per active call.

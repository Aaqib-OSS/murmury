---
title: AI services
description: The AI services Murmury can answer through, where keys are kept, how models are chosen, and what each sends where.
---

# AI services

Murmury does not include a model. You choose the service that writes the answers, with your own account, and
you can change it for each call.

## Supported services

| Service | Setting ID | Address | Key |
|---|---|---|---|
| Anthropic (Claude) | `anthropic` | Anthropic's API | Required |
| OpenAI | `openai` | `https://api.openai.com/v1` | Required |
| Google Gemini | `gemini` | `https://generativelanguage.googleapis.com/v1beta/openai/` | Required |
| xAI (Grok) | `xai` | `https://api.x.ai/v1` | Required |
| Groq | `groq` | `https://api.groq.com/openai/v1` | Required |
| Mistral | `mistral` | `https://api.mistral.ai/v1` | Required |
| OpenRouter (many models) | `openrouter` | `https://openrouter.ai/api/v1` | Required |
| Ollama (local) | `ollama` | `http://localhost:11434/v1` | None |
| LM Studio (local) | `lm-studio` | `http://localhost:1234/v1` | None |
| Your own server (OpenAI-compatible) | `custom` | The address you enter | Optional |

The **setting ID** is what [managed settings](managed-settings.md) use. Anthropic is reached through its own SDK,
with prompt caching, a separate fast question check and answers prepared before the call. Every other service
speaks the OpenAI chat format and shares one client.

## Connect a service

On the setup screen (on the **Model** page of the home screen, in the next release), pick the service, then:

1. Paste the API key. Murmury keeps it in the macOS Keychain or Windows Credential Manager, never in a file.
2. Murmury checks the key with a free call and lists the service's models.
3. Pick the model. Murmury preselects a suggested one.

Keys can also come from environment variables, which is useful for scripted setups:

| Service | Variables, first found wins |
|---|---|
| Anthropic | `MURMURY_ANTHROPIC_API_KEY`, `ANTHROPIC_API_KEY` |
| OpenAI | `OPENAI_API_KEY` |
| Gemini | `GEMINI_API_KEY`, `GOOGLE_API_KEY` |
| xAI | `XAI_API_KEY` |
| Groq | `GROQ_API_KEY` |
| Mistral | `MISTRAL_API_KEY` |
| OpenRouter | `OPENROUTER_API_KEY` |
| Your own server | `MURMURY_CUSTOM_API_KEY` |

## How models are chosen

The model list always comes from the service, so a new model shows up without an update to Murmury. Models
that cannot write a chat answer (embeddings, speech, images, moderation) are hidden.

The suggested model comes from a short list on Murmury's website (`https://murmury.pages.dev/models.json`),
read at most once a day. When the site cannot be reached, or [managed settings](managed-settings.md) block outside
requests, Murmury uses patterns built into the app instead. IT can also preselect a model with the `model`
setting.

## What each service receives

For each line the other side says, the service receives the line, the last questions and answers of the call,
and the call material. It never receives audio. Read each service's terms for how it handles API data.

> **Warning:** Free tiers can use what you send. Gemini's free tier may use it to improve Google's products, and
> OpenRouter's free models (names ending in `:free`) are run by hosts that may log it. Use a paid key, a local
> model or your own server for company documents.

## Cost

You pay the service directly, at its API prices. Murmury keeps the material in the service's prompt cache for
the call, so each question pays only a small part of it. Measured with Claude Sonnet 5.5 and an 84,000-token
document set: about $0.43 to cache the documents for an hour and about $0.024 per question. The window shows
how many tokens were cached and the estimated cost.

## Choose a service for your company

| You want | Use |
|---|---|
| The best answers with no setup | A paid cloud key: Anthropic, OpenAI or Gemini |
| Nothing to leave the computer | [Ollama or LM Studio](local-models.md) on the same computer |
| One model for everyone, on your own machines | [Your own model server](own-model-server.md), fixed with [managed settings](managed-settings.md) |
| Several providers behind one key and one bill | OpenRouter, or a gateway such as LiteLLM as [your own server](own-model-server.md) |

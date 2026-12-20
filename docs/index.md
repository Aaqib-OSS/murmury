---
title: Murmury documentation
nav: Overview
description: Install Murmury, run your first call, connect your company's tools and roll it out to a team.
---

# Murmury documentation

Murmury is an open-source AI harness for calls. It listens to the call on your computer, transcribes it
locally, notices when someone asks you a question, and shows an answer from your own documents and tools in a
small window that screen sharing does not show. You choose the AI model: a cloud service with your own key,
a model on your computer, or your company's own server.

These pages cover everything from the first install to a rollout across a company.

## Where to start

| If you want to | Read |
|---|---|
| Try Murmury on your computer | [Install](install.md) and [Quickstart](quickstart.md) |
| Understand what happens to the audio and the documents | [How it works](how-it-works.md) and [Security and privacy](security.md) |
| Use your company's model instead of a cloud service | [Your own model server](own-model-server.md) |
| Bring in documents from Notion, SharePoint, a wiki or a shared folder | [Sources](sources.md) and [mcp.json reference](mcp-json.md) |
| Let Claude Code, Cursor or your own agent follow the call | [Other apps follow the call](mcp-server.md) |
| Roll Murmury out to a team with MDM or Group Policy | [Deployment overview](deployment.md) and [Managed settings](managed-settings.md) |
| Tell your network team what Murmury connects to | [Network and firewall](network.md) |

## The parts of Murmury

- **The call window** shows one card per question, with the answer and its sources. It stays on top, and the
  people on the call never see it, even when you share your screen.
- **Your documents** (PDF, Word, Excel, PowerPoint, OpenDocument, CSV, RTF, web pages, text) are read on your computer
  before the call. Every answer names the page, sheet or cell it comes from.
- **Sources** are your company's tools, reached through the
  [Model Context Protocol](https://modelcontextprotocol.io) (MCP). Murmury only reads from them.
- **The AI model** writes the answers. Murmury works with Anthropic, OpenAI, Google Gemini, xAI, Groq,
  Mistral, OpenRouter, Ollama, LM Studio and any server that speaks the OpenAI chat format.
- **Managed settings** let IT fix the model, the sources and what may leave the company, on every computer.

## Versions

The pages describe the current version, **Murmury 0.2**. A box at the top of a page or section marks what
comes in the **next release**: it is already in the source code on GitHub, and it reaches the downloadable app
with the next version. See the [changelog](changelog.md).

Murmury is free software under the GPL-3.0 license. The code, the issues and these pages live on
[GitHub](https://github.com/GianlucaBave/murmury).

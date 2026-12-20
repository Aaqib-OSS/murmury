---
title: Quickstart
description: Your first call with Murmury in five minutes, and a way to try it without a call.
---

# Quickstart

This takes about five minutes, plus the one-time download of the speech model.

## 1. Create a call

Open Murmury. The home screen lists your saved calls; press **+** for a new one. A call keeps its documents
(where they are on disk, never a copy), its description and its settings, so you can reuse it next time.

## 2. Add your documents

Drop the files the answers should come from: a deck, a price list, a contract, a product spec. Murmury reads
PDF, Word, Excel, PowerPoint, OpenDocument text, CSV, RTF, saved web pages, Markdown and text files. See
[Documents and call material](documents.md).

## 3. Say what the call is

Describe the call in a sentence or two, for example "a seed pitch to two investors who read our deck". Murmury
can suggest names the transcription should get right (people, products, companies): check them and add any it
missed.

## 4. Pick the AI service

Choose a service and connect it:

- **A cloud service** (Anthropic, OpenAI, Gemini and others): paste your API key. It is kept in the macOS
  Keychain or Windows Credential Manager.
- **A model on this computer**: start [Ollama or LM Studio](local-models.md) and pick it. No key needed.
- **Your company's server**: pick **Your own server · OpenAI-compatible** and enter its address. See
  [Your own model server](own-model-server.md).

Then choose the model. The list comes from the service itself, and Murmury preselects a suggested one.

## 5. Start listening

Press **Start Listening** and join your call in any app: Zoom, Google Meet, Microsoft Teams, Webex, a phone
call on the computer. When someone asks you a question, a card appears with what to say and where it comes from.

| Shortcut | What it does |
|---|---|
| `⌥ Space` (Alt+Space on Windows) | Type a question yourself |
| `⌥ K` (Alt+K) | Clear the cards |

On a Mac these shortcuts work even while the call app is in front.

> **Note:** Where the law asks for it, tell the other people on the call that an assistant is listening. In
> the EU and in Switzerland, transcribing someone's voice without telling them is a legal risk.

## Try it without a call

On a Mac, the repository has a demo document and a script that asks questions through your speakers, the way
the other side of a call would:

1. Start Murmury with [`docs/demo/q3-review.md`](https://github.com/GianlucaBave/murmury/blob/main/docs/demo/q3-review.md)
   as the document, and press **Start Listening**.
2. In a terminal, from the repository folder, run:

```bash
zsh docs/demo/ask.sh
```

A voice asks three questions, and the cards appear.

## Next

- [The call window](call-window.md): cards, sources, shortcuts.
- [Answer style](documents.md#answer-style): talking points, key facts or a script.
- [Sources](sources.md): bring in documents from your company's tools.

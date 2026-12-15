---
title: Local models
description: Run the answer model on your own computer or on another machine in your network with Ollama or LM Studio.
---

# Local models

With Ollama or LM Studio, the model runs on hardware you control. On the same computer, nothing from the call
leaves it at all: audio, transcript, documents and answers all stay there.

## On this computer

1. Install [Ollama](https://ollama.com) or [LM Studio](https://lmstudio.ai) and download a model.
2. Start it. Ollama listens on `http://localhost:11434`; in LM Studio, start its local server
   (`http://localhost:1234`).
3. In Murmury, pick **Ollama · local** or **LM Studio · local**. No key is needed. The model list comes from the
   server.

## Context length

All the call material goes to the model with every question. Local servers often start with a short context
(a few thousand tokens) and cut what does not fit, without an error. Set a long context in the server, for
example 32k tokens or more, and choose a model that supports it. Murmury warns you when it sees that the
material was cut.

## Which model

Measured on a MacBook with an M5 and 24 GB of memory, Ollama 0.40.14, a 27,000-token document and a 32k context:

| Model | Size | First text | Full answer | Notes |
|---|---|---|---|---|
| `gemma3:12b` | 8.2 GB | 0.3 to 0.5 s | 4 to 10 s | The most faithful answers |
| `qwen3:8b` | 5.2 GB | 0.3 to 0.5 s | 4 to 10 s | |
| `llama3.2:3b` | | fast | | Made up numbers: not recommended |

The first question of a call takes longer, because the server reads the documents: 89 to 99 s in the same test.

## On another computer

A bigger machine (a Mac Studio or Mac mini with lots of memory, a PC with a GPU) can run the model for you.

1. On that machine, open Ollama to the network: start it with `OLLAMA_HOST=0.0.0.0 ollama serve`, or in the
   Ollama app set `OLLAMA_HOST` to `0.0.0.0` and restart it.
2. In Murmury, pick Ollama or LM Studio and type that machine's address in the **Connection** row, for example
   `http://mac-mini.local:11434`, then press Return.

Only `http://` and `https://` addresses are accepted, a trailing slash is ignored, and `/v1` is added if you
leave it out. Leave the field empty to use this computer again. Transcription stays on your computer; the
question and the material go to the other machine.

> **Warning:** Ollama has no login. Anyone who can reach its port can use it. Open it only on a network you
> trust, or put it behind a server that asks for a token and use [Your own model server](own-model-server.md).

From the command line:

```bash
uv run python -m copilot.app --provider ollama --address http://mac-mini.local:11434
```

## For a whole team

To give everyone the same model on a shared server, with a token and your own certificate, use
[Your own model server](own-model-server.md) and fix it with [managed settings](managed-settings.md).

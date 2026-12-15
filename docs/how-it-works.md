---
title: How it works
description: The path from the call's audio to an answer on screen, what runs on your computer and what goes to the AI service.
---

# How it works

Murmury is a harness around a model. It hears the call, decides when a question was asked, gives the model
the question and your material, and shows the answer. Everything except the model's answer runs on your
computer.

## From the call to an answer

1. **Hear.** A small helper reads the call app's audio inside the operating system: ScreenCaptureKit on macOS,
   WASAPI loopback on Windows. It hears the other side whether you use headphones or speakers, because it reads
   the sound before it reaches your output device. No bot joins the meeting.
2. **Transcribe.** The audio is cut into utterances at short pauses and transcribed on your computer with
   Whisper. Text arrives while the person is still speaking, so it is usually ready when they stop. The
   audio is never saved and never leaves the computer.
3. **Decide.** Only the other side's lines can trigger an answer; your microphone never does. For each line,
   Murmury starts the answer at once. With Anthropic, a fast model checks in parallel whether the line is a
   question; with the other services, the answer model itself replies "skip" to a line that is not one.
   Either way, a line that is not a question is dropped.
4. **Answer.** The model gets the line, the last questions and answers of this call, and your material: the documents, what your
   [sources](sources.md) returned, and anything [another app](mcp-server.md) added. The answer must come from that
   material only. Every line names its source, and when the material does not answer the question, the card
   says so instead of guessing.
5. **Show.** The answer streams into a card in the call window, which screen sharing does not show. Click a
   source to see the passage it came from.

## What runs where

| Step | Where it runs | What leaves the computer |
|---|---|---|
| Audio capture | Your computer | Nothing |
| Transcription | Your computer | Nothing (the speech model is downloaded once) |
| Reading documents | Your computer | Nothing |
| Reading sources | Your computer, talking to your MCP servers | The requests your MCP servers need |
| Question check and answer | The AI service you chose | The line, recent lines and your material |
| The window | Your computer | Nothing |

With Ollama or LM Studio on the same computer, nothing leaves it at all. With your company's server, the text
goes only to that server. See [Network and firewall](network.md) for every address Murmury contacts.

## Why answers are fast

- Transcription runs while the person speaks.
- The answer starts before the question check finishes, and is dropped if the line was not a question.
- The material is sent once and kept in the service's prompt cache for the call, so each question pays only a
  small part of it. Anthropic gets an explicit cache; services with automatic caching reuse the start of the
  message, where Murmury puts the material.
- Before the call, Murmury can prepare answers to the questions it expects (with Anthropic). A prepared answer
  shows at once, and the live one replaces it when it is complete.

Measured on a MacBook Pro with Claude Sonnet 5.5 (7 October 2026): first text 0.64 to 0.80 s after a new
question ends, the full answer in 2.1 to 2.4 s; a prepared answer in 0.50 s; small talk dropped in 0.24 s.

## What Murmury keeps

Nothing from the call. The transcript, the questions and the answers live in memory and are gone when you
quit. Saved calls keep only their name, where the documents are, the description and the settings. See
[Security and privacy](security.md).

---
title: Troubleshooting
description: Fixes for the problems people meet most often, from install to sources and managed settings.
---

# Troubleshooting

Find the message you see, or the symptom, and follow the fix. If it does not help, open an
[issue on GitHub](https://github.com/GianlucaBave/murmury/issues) with your system, Murmury's version and the
exact message.

## Install and start

**macOS says Murmury cannot be opened.** The app is not notarized yet. Open System Settings, Privacy &
Security, and press **Open Anyway** next to the message about Murmury.

**Windows says "Windows protected your PC".** The build is not signed yet. Press **More info**, then
**Run anyway**.

**The first Start Listening takes minutes.** The speech model is downloading, once: about 1.6 GB on a Mac,
460 MB on Windows. Later starts take about 20 seconds. On a network that blocks Hugging Face, see
[The speech model](network.md#the-speech-model).

**"Audio helper not found" or "Audio helper is not executable".** You are running from the source code without
the audio helper. Build it as in [Run from source](install.md#run-from-source).

## No cards appear

**Murmury hears nothing.** On a Mac, check that **Screen & System Audio Recording** is allowed for Murmury in
System Settings, Privacy & Security. When you run from source, it must be allowed for the app you start it from,
such as Terminal. Quit and reopen after changing it.

**Murmury hears the call but answers nothing.** Only lines from the other side of the call can start an answer,
and only questions get one. Try a clear question from the other side, or type one with `⌥ Space`.

**"Murmury did not take this as a question to answer from the documents."** The line you typed was not taken as
a question. Ask it as a question about the material.

**"... key rejected".** The AI service refused the key. Check that it is the right key for that service, that it
is active, and that the account has credit. Paste it again on the setup screen.

**"Could not reach the model".** The service or your server did not answer. Check the network, the address
(for your own server or a local one), and that the server is running.

## Answers

**"... cut your documents".** A local server kept only what fits its context length. Set a longer context in
Ollama or LM Studio, or use fewer documents. See [Local models](local-models.md#context-length).

**The answer says the documents do not cover it, but they do.** Check that the document was read: a scanned
PDF without a text layer has no text, and the setup screen warns about it. For Excel, the values are the ones
saved in the file; open and save it in Excel so formulas are current.

**Names are transcribed wrong.** Add them to **Names to transcribe**, or press **Suggest** to take them from the
documents.

## Window and shortcuts

**"Warning: this window may be visible when you share your screen."** The operating system did not confirm
that the window is hidden. On Windows this needs Windows 10 version 2004 or later. Do not share your screen
until it is fixed, and [check it](security.md#check-that-the-window-is-hidden).

**"Global shortcut off".** macOS refused a shortcut, usually one that uses only the Option key. It still works
while Murmury is in front.

## Sources

**"missing secret ..."** A `${keychain:NAME}` or `${env:NAME}` placeholder in `mcp.json` has no value. Paste
the server again with its token on the Sources page, or set the value. See [Secrets](mcp-json.md#secrets).

**"sign in first, on the Sources page".** The server needs an account. Press **Sign in** on its row.

**"... is not marked read-only by the server, so Murmury does not call it".** Murmury calls only read-only
tools. Choose another tool, or ask the server's owner to mark it `readOnlyHint: true` if it really only reads.

**"only the first 50 resources were read" or "cut at 300,000 characters from this server".** The server offers
more than one call can use. Name the resources you need with `resources` and set `list_resources` to `false`.
See [mcp.json reference](mcp-json.md#server-options).

**"Sign-in failed".** The message after it says why. A sign-in server that does not support PKCE with S256 is
refused. For Microsoft 365 or Google Workspace, IT usually has to register Murmury and give you a client ID.
See [OAuth](mcp-json.md#oauth).

## Managed settings

**"Your organization doesn't allow ..."** IT fixed the AI services you may use. Pick one of the allowed ones.

**Every AI service is stopped.** The managed settings exist but cannot be read, for example because of a typo in
the JSON or a `ca_bundle` file that is missing. The setup screen (and the Organization page, next release) says
which. Murmury stops instead of falling back to a cloud service. IT fixes it where it was set.

**A key in the settings is listed as ignored.** Murmury does not know it, usually because of a misspelling.
Compare it with the [list of keys](managed-settings.md#the-settings).

---
title: Security and privacy
description: What Murmury reads, what it sends, what it stores, how secrets are kept, and how the window stays out of screen sharing.
---

# Security and privacy

Murmury is built so that a security review is short: it saves nothing from the call, sends text only to the
services you choose, keeps secrets in the operating system's credential store, and its code is open.

## Data flow

| Data | Where it goes | Kept |
|---|---|---|
| Call audio | Stays on the computer, transcribed locally | Never written to disk |
| Transcript | In memory; the line being answered goes to the AI service | Gone when Murmury quits |
| Questions and answers | Between the computer and the AI service | Gone when Murmury quits |
| Documents | Read on the computer; their text goes to the AI service with each question | Never copied; a saved call keeps only their location |
| Source content (MCP) | Read from your MCP servers; goes to the AI service like the documents | Gone when Murmury quits |
| API keys, tokens, sign-ins | The credential store | Until you remove them |

What the AI service does with the text it receives is set by its terms and your agreement with it. With a model
on the computer or [your own server](own-model-server.md), the text never leaves your infrastructure.

## What is stored

| What | Where |
|---|---|
| Preferences and saved calls (names, document locations, descriptions, settings) | macOS: `~/Library/Preferences/com.murmury.Murmury.plist`. Windows: `HKEY_CURRENT_USER\Software\Murmury\Murmury`. Linux: `~/.config/Murmury/Murmury.conf` |
| Sources list | `mcp.json`, see [mcp.json reference](mcp-json.md#where-it-is) |
| Secrets | macOS Keychain or Windows Credential Manager, see [Files and credentials](reference.md#files-and-credentials) |
| Speech model | The Hugging Face cache, see [Network and firewall](network.md#the-speech-model) |

No transcript, answer, audio or document text is ever written to disk by Murmury.

## Secrets

- API keys and MCP tokens are kept in the macOS Keychain or Windows Credential Manager, never in a settings file.
- `mcp.json` holds placeholders such as `${keychain:wiki-token}` instead of tokens. A token pasted on the
  Sources page is moved to the credential store before the file is written.
- Managed settings never hold secrets.
- Sign-ins to MCP servers happen in the browser, with OAuth 2.1 and PKCE. Murmury never sees the password.

## Sources are read-only

Murmury reads MCP resources and calls only tools that the server marks read-only (`readOnlyHint: true`). It
cannot write, send or delete anything through a source. Each person signs in with their own account, so a call
can only see what that person may already see. A server that runs a program on the computer is added only
after the person confirms it.

## Other apps on the computer

> **Next release:** Murmury's own MCP server comes with the next version of the app.

[Other apps follow the call](mcp-server.md) is off by default. When it is on, Murmury listens on `127.0.0.1`
only, refuses requests whose Host or Origin is not this computer (so a web page cannot reach it), requires a
token kept in the credential store, and asks the person to allow each app the first time it connects. The
transcript and actions are separate switches, both off by default. IT can turn the whole feature off.

## Hidden from screen sharing

The call window and the source viewer are excluded from screen capture by the operating system:

- **macOS:** `NSWindowSharingNone`. ScreenCaptureKit (used by Zoom, Meet and Teams), `screencapture` and
  `CGWindowListCreateImage` see nothing of the window.
- **Windows:** `SetWindowDisplayAffinity` with `WDA_EXCLUDEFROMCAPTURE`, on Windows 10 version 2004 and later.

### Check that the window is hidden

From the source code, on a Mac:

```bash
uv run --with pillow --with numpy python scripts/check_hidden.py
```

It shows a window set up like Murmury's next to an ordinary one and captures the screen three ways, first with
hiding off (the window must appear) and then on (it must not). On macOS 26.6.2 (6 November 2026): 93,017 pixels
of the test window with hiding off, 0 with hiding on, in all three captures. On Windows, run
`scripts/check_hidden_windows.py`. Run the check again after an operating system update.

## Permissions

| System | Permission | Why |
|---|---|---|
| macOS | Screen & System Audio Recording | To hear the call app's audio through ScreenCaptureKit. Murmury does not record the screen. |
| macOS | Microphone | To hear your side of the call. Your lines never trigger an answer. |
| Windows | None beyond a normal user | Audio through WASAPI loopback |

Global shortcuts on macOS use the Carbon hot-key API, which needs no Accessibility or Input Monitoring
permission.

## Consent and acceptable use

Murmury reminds you to tell the other people on a call that an assistant is transcribing. Where the law asks for
consent to transcription, as in the EU and in Switzerland, you are responsible for asking. Do not use Murmury in
exams, tests or job interviews.

## Open source

Murmury is GPL-3.0. The code, the build recipes and the tests are public on
[GitHub](https://github.com/GianlucaBave/murmury), so a security team can read exactly what the app does and build
it themselves. Contributions are reviewed before any of their code runs.

## Report a vulnerability

Do not open a public issue. Report it privately through GitHub: the repository's
[Security tab](https://github.com/GianlucaBave/murmury/security), **Report a vulnerability**. The full policy
is in [SECURITY.md](https://github.com/GianlucaBave/murmury/blob/main/SECURITY.md).

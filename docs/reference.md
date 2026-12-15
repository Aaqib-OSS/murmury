---
title: Reference
description: Command-line options, environment variables, files and credential store entries.
---

# Reference

## Command line

From the source code, start Murmury with options instead of the setup screen:

```bash
uv run python -m copilot.app --docs plan.pdf model.xlsx --situation "a seed pitch to an investor" --provider anthropic
```

| Option | What it does |
|---|---|
| `--docs FILE ...` | The documents for the call. Without it, the setup screen opens. |
| `--situation TEXT` | What the call is, for example `"a seed pitch to an investor"`. |
| `--vocabulary TEXT` | Names the transcription should get right, comma separated. |
| `--prepare N` | Prepare answers to N expected questions before the call. |
| `--provider ID` | The AI service, by its [setting ID](ai-services.md#supported-services). |
| `--model NAME` | The answer model. |
| `--address URL` | Ollama or LM Studio on another computer, or your own server. |
| `--mcp-server` | Let other apps on this computer follow the call. Next release. |
| `--mcp-transcript` | With `--mcp-server`: let them read the transcript too. Next release. |
| `--mcp-actions` | With `--mcp-server`: let them add material and ask questions. Next release. |
| `--show-in-screenshots` | Testing only: let screenshots and screen sharing see the window. |

Other entry points:

| Command | What it does |
|---|---|
| `uv run python -m copilot.listen system` | Live transcription of the computer's audio, in the terminal |
| `uv run python -m copilot.mcp_server config` | Print the settings another app needs to connect to Murmury. Next release. |

Managed settings take precedence over the command line: a locked service or address cannot be changed with
`--provider` or `--address`.

## Environment variables

| Variable | What it does |
|---|---|
| `MURMURY_MANAGED_CONFIG` | Read [managed settings](managed-settings.md) from this file instead of the system's place. For trials and tests. |
| `MURMURY_MCP_CONFIG` | Read the sources list from this file instead of [`mcp.json`](mcp-json.md). |
| `MURMURY_ANTHROPIC_API_KEY`, `ANTHROPIC_API_KEY` | The Anthropic key. |
| `OPENAI_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `XAI_API_KEY`, `GROQ_API_KEY`, `MISTRAL_API_KEY`, `OPENROUTER_API_KEY` | The key for that service. |
| `MURMURY_CUSTOM_API_KEY` | The key or token for your own server. |
| `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY` | A proxy for Murmury's connections. |
| `HF_HUB_CACHE`, `HF_ENDPOINT` | Where the speech model is cached, and a mirror to download it from. |

## Files and credentials

| What | macOS | Windows | Linux |
|---|---|---|---|
| Preferences and saved calls | `~/Library/Preferences/com.murmury.Murmury.plist` | `HKEY_CURRENT_USER\Software\Murmury\Murmury` | `~/.config/Murmury/Murmury.conf` |
| Sources list | `~/Library/Application Support/Murmury/mcp.json` | `%APPDATA%\Murmury\mcp.json` | `~/.config/murmury/mcp.json` |
| Managed settings | See [Managed settings](managed-settings.md#where-murmury-looks) | | |
| Speech model | `~/.cache/huggingface/hub` | `%USERPROFILE%\.cache\huggingface\hub` | `~/.cache/huggingface/hub` |

Secrets are in the macOS Keychain or Windows Credential Manager:

| Service | Account | What it holds |
|---|---|---|
| `Murmury` | `<service ID>-api-key`, like `anthropic-api-key` | An AI service key |
| `Murmury` | `mcp-server-token` | The token other apps use to connect to Murmury (next release) |
| `murmury-connectors` | `mcp:<name>` | A value used by a `${keychain:<name>}` placeholder in `mcp.json` |
| `murmury-connectors` | `mcp-oauth:<server name>` | A sign-in to an MCP server (next release) |
| `murmury-connectors` | `mcp-oauth-client:<sign-in server>` | Murmury's own registration with a sign-in server (next release) |

### Remove everything

Quit Murmury, delete the app, then delete the files above and the credential store entries for the services
`Murmury` and `murmury-connectors`. On a Mac, Keychain Access lists them when you search for "murmury".

## Related references

- [Managed settings](managed-settings.md): every key IT can set.
- [mcp.json reference](mcp-json.md): every source option.
- [Other apps follow the call](mcp-server.md#what-apps-can-read-and-do): the tools and resources Murmury offers to other apps.
- [Supported formats](documents.md#supported-formats): what Murmury reads from each file type.

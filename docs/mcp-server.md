---
title: Other apps follow the call
description: Let Claude Code, Cursor, n8n or your own agent read the call and ask Murmury questions, through Murmury's local MCP server.
since: next
---

# Other apps follow the call

Murmury can be an MCP server for other apps on the same computer: Claude Code, Cursor, n8n or your company's
own agent. While you are on a call they can read the questions Murmury heard and its answers, and, if you let
them, add material for the call and ask Murmury questions. It is off until you turn it on, and you allow each
app the first time it connects.

## What apps can read and do

| Tool | Resource | What it gives |
|------|----------|---------------|
| `call_status` | `murmury://call/status` | Whether a call is running, which AI service and model answer, the documents loaded, the material apps added |
| `questions` | `murmury://call/questions` | The questions heard in this call and Murmury's answers, each line with its source |
| `transcript` | `murmury://call/transcript` | What was said in the last minutes, as text. Off unless you turn it on |
| `add_material` | | Text, or a document on this computer, becomes material for the rest of the call. Off unless you turn it on |
| `ask` | | A question to Murmury, answered from the call's documents and shown as a card in its window, at most 6 a minute. Off unless you turn it on |

Apps can subscribe to the resources and get a notice each time they change, so an agent can follow the call
live without asking again and again.

Each action shows in Murmury's window: added material is counted in the apps line and listed with a **Remove** button, and a
question asked by an app shows as a card that says which app asked. Asking uses your own AI service, so it is
billed like your own questions.

## Turn it on

On the **Apps** page, in the sidebar of Murmury's home screen, turn on **Other apps can follow the call**. A
second row appears:

- **read what is said** lets apps read the transcript.
- **add material and ask** lets apps use `add_material` and `ask`.

The switches are saved for every call and take effect with the next call. When you run Murmury from the
command line, `--mcp-server`, `--mcp-transcript` and `--mcp-actions` do the same for one run.

## Connect an app

Press **Copy settings**. Murmury puts this on the clipboard, with your token in place of `<token>`:

```json
{
  "mcpServers": {
    "murmury": {
      "type": "http",
      "url": "http://127.0.0.1:47811/mcp",
      "headers": {"Authorization": "Bearer <token>"}
    }
  }
}
```

The token is what keeps other programs out, so paste it only into the app's MCP settings and never into a chat
or a shared file. You can print the same settings in a terminal with `python -m copilot.mcp_server config`.

### Claude Code

Save the settings in a file, like `murmury.json`, and start Claude Code with `claude --mcp-config murmury.json`.
You can also save them as `.mcp.json` in a project folder; Claude Code asks once whether to use it. Then start a
call in Murmury and ask Claude something like "What did the customer ask so far?".

### Cursor

Paste the `murmury` entry into `mcpServers` in `~/.cursor/mcp.json` (for every project) or `.cursor/mcp.json`
(for one project). The shape is the same as Claude Code's. We have not tested Cursor ourselves yet; if it does
not connect, please open an issue.

### n8n and other apps

Any MCP client that speaks **Streamable HTTP** can connect. Give it:

- the address `http://127.0.0.1:47811/mcp`
- the header `Authorization: Bearer <token>`

The app must run on the same computer as Murmury, not on another computer and not inside Docker: Murmury listens
only on `127.0.0.1` and refuses requests that come from anywhere else, so a web page or another machine cannot
reach it.

## Allow each app

The first time an app connects, Murmury's window asks: "Claude Code wants to read this call". Press **Allow** or
**Deny**. Until you allow it, the app sees the list of tools and nothing of the call. Murmury remembers the apps
you allowed. While apps are reading, the window shows one line, like "2 apps reading · 1 added". **Show** opens
the list under it: each app with **Stop**, which cuts it off until Murmury restarts, and each material an app
added with **Remove**.

The **Apps** page lists the apps you allowed, what each may do and when each last connected. **Remove** forgets
one: the next time it connects, Murmury asks again. Murmury keeps only the app's name and that time, never what
it read.

## For IT: managed.json

The company's `managed.json` (see [Managed settings](managed-settings.md) for where it
goes) can turn this off for everyone, or limit what apps may use. Add `mcp_server` to the file:

```json
{
  "provider": "custom",
  "address": "https://llm.example.com/v1",
  "mcp_server": {"enabled": false}
}
```

or, to let apps read the questions and answers but not the transcript and not act:

```json
  "mcp_server": {"tools": ["call_status", "questions"]}
```

The tool names are `call_status`, `questions`, `transcript`, `add_material` and `ask`. A switch the company
turned off cannot be turned on from the setup screen, which says why.

## Privacy

- Nothing is saved. The call lives in Murmury's memory and is gone when Murmury closes; the transcript keeps at
  most the last 30 minutes.
- The token is made once and kept in the macOS Keychain or the Windows Credential Manager (service `Murmury`,
  account `mcp-server-token`), never in a file. Delete it there to make a new one; then copy the settings again.
- What an app reads goes where that app sends it. If you connect an app that uses a cloud model, the questions
  and answers it reads go to that cloud.

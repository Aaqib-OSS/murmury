---
title: mcp.json reference
description: Every option of Murmury's MCP server list, with secrets, sign-in options, limits and complete examples.
---

# mcp.json reference

Murmury keeps its list of [sources](sources.md) in `mcp.json`, in the shape other MCP apps use. The Sources page
writes it for you; edit it by hand for options the page does not show, or to prepare one for a team.

## Where it is

| System | Path |
|---|---|
| macOS | `~/Library/Application Support/Murmury/mcp.json` |
| Windows | `%APPDATA%\Murmury\mcp.json` |
| Linux | `$XDG_CONFIG_HOME/murmury/mcp.json`, by default `~/.config/murmury/mcp.json` |

The `MURMURY_MCP_CONFIG` environment variable points Murmury at another file. IT can set the list for everyone
with `mcp_servers` in the [managed settings](managed-settings.md), in the same shape as `mcpServers` here.

## Shape

```json
{
  "mcpServers": {
    "handbook": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/Users/me/Handbook"],
      "resources": ["file:///Users/me/Handbook/pricing.md"]
    },
    "wiki": {
      "url": "https://mcp.example.com/mcp",
      "headers": {"Authorization": "Bearer ${keychain:wiki-token}"},
      "tools": [{"name": "search", "arguments": {"query": "pricing"}, "title": "Pricing pages"}]
    }
  }
}
```

Each key under `mcpServers` is a server's name, shown in the app and in each source's citation. A server has
either a `url` (it runs somewhere else) or a `command` (Murmury starts it on this computer).

## Server options

| Option | For | What it does |
|---|---|---|
| `url` | HTTP servers | The server's Streamable HTTP address. |
| `headers` | HTTP servers | Headers sent with every request, such as `Authorization`. Use a [placeholder](#secrets) for tokens. |
| `oauth` | HTTP servers | [Sign-in options](#oauth), for servers that need an account. Next release. |
| `command` | Local servers | The program to start. It talks to Murmury on standard input and output. |
| `args` | Local servers | The program's arguments, a list of strings. |
| `env` | Local servers | Environment variables for the program. Use a [placeholder](#secrets) for secrets. |
| `cwd` | Local servers | The folder the program starts in. |
| `resources` | All | Resource URIs to read, in addition to the ones the server lists. |
| `list_resources` | All | `false` reads only the `resources` you name, not everything the server lists. Default `true`. |
| `tools` | All | Read-only tools to call before each call, with their arguments. See [tools](#tools). |
| `timeout` | All | Seconds to wait for each answer from the server. Default `20`. |
| `icon` | All | A website whose icon the Sources page shows, when the server gives none. Next release. |

## What Murmury reads

For each server, before each call:

1. every resource the server lists (unless `list_resources` is `false`);
2. the resources named in `resources`;
3. the output of each tool named in `tools`.

Only text is kept. At most 50 resources and 300,000 characters per server are read; the rest is left out with a
warning in the app.

## Tools

A tool entry is a tool name, or an object:

```json
{"name": "search", "arguments": {"query": "Acme renewal"}, "title": "Acme renewal"}
```

| Field | What it does |
|---|---|
| `name` | The tool's name on the server. |
| `arguments` | The arguments to pass, as the tool's input schema describes them. |
| `title` | The name this output gets in the call material and in citations. Default: the tool's name. |

Murmury calls a tool only when the server marks it read-only (`"annotations": {"readOnlyHint": true}`). Any
other tool is refused with a warning, whatever the file says. The lookups you choose on the Sources page are
written here as tool entries.

## Secrets

Never put a token in the file. Use a placeholder; Murmury replaces it when it connects:

| Placeholder | Takes the value from |
|---|---|
| `${env:NAME}` | The environment variable `NAME` |
| `${keychain:NAME}` | The credential store: service `murmury-connectors`, account `mcp:NAME` |

Placeholders work in `url`, `headers`, `command`, `args`, `env` and `oauth.clientSecret`. When you paste a server
with a token on the Sources page, Murmury moves the token to the credential store and writes a placeholder.

The simplest way to store a token is to paste the server with it on the Sources page. To store one yourself on
a Mac (the command asks for the value, so it never sits in your shell history):

```bash
security add-generic-password -s murmury-connectors -a mcp:wiki-token -w
```

## OAuth

> **Next release:** Signing in to MCP servers comes with the next version of the app.

A server that answers `401 Unauthorized` needs a sign-in. Murmury follows the MCP authorization spec: it reads
the server's protected resource metadata (RFC 9728) and the sign-in server's metadata (RFC 8414 or OpenID
discovery), then signs the person in with OAuth 2.1 and PKCE (S256) in their browser. A sign-in server
without S256 is refused. When the sign-in server allows
dynamic client registration, Murmury registers itself and nothing needs to be set.

For sign-in servers where the company registers apps itself, such as Microsoft Entra ID or Google Workspace,
register Murmury as a public client with the redirect URI `http://127.0.0.1:<port>/callback`, and add:

```json
"oauth": {
  "clientId": "00000000-0000-0000-0000-000000000000",
  "clientSecret": "${keychain:crm-client-secret}",
  "scopes": ["openid", "offline_access"],
  "callbackPort": 47812,
  "issuer": "https://login.example.com"
}
```

| Field | What it does |
|---|---|
| `clientId` | The app registration's client ID. |
| `clientSecret` | Only if the registration has one. Use a placeholder. |
| `scopes` | The scopes to ask for. Default: the scope the server asks for in its 401 answer, else the scopes its metadata lists. Murmury adds `offline_access` when the sign-in server supports it, so it can refresh tokens. |
| `callbackPort` | A fixed port for the redirect URI, when the registration needs an exact address. Default: a free port. |
| `issuer` | The sign-in server, when the MCP server's metadata does not name it. |

Tokens are kept in the credential store (service `murmury-connectors`, account `mcp-oauth:<server name>`) and
refreshed when they expire.

## Examples

### A shared folder

```json
{
  "mcpServers": {
    "handbook": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/Volumes/Team/Handbook"],
      "tools": [{"name": "read_text_file", "arguments": {"path": "/Volumes/Team/Handbook/pricing.md"}, "title": "Pricing"}]
    }
  }
}
```

This needs Node.js on the computer. The server reads only the folders you pass to it.

### Notion

```json
{
  "mcpServers": {
    "notion": {
      "url": "https://mcp.notion.com/mcp",
      "tools": [{"name": "search", "arguments": {"query": "Acme renewal"}, "title": "Acme renewal"}]
    }
  }
}
```

Press **Sign in** on the Sources page the first time. Check the tool name and its arguments with **Check**: they
are the server's own.

### A company server with a token

```json
{
  "mcpServers": {
    "wiki": {
      "url": "https://mcp.wiki.example.com/mcp",
      "headers": {"Authorization": "Bearer ${keychain:wiki-token}"},
      "timeout": 30
    }
  }
}
```

## Build your own server

Any MCP server works, so a team can expose an internal system to Murmury with an official MCP SDK
([TypeScript, Python and others](https://modelcontextprotocol.io/docs/sdk)). Keep it read-only: list the useful
documents as resources, or offer a search tool and mark it `readOnlyHint: true`.

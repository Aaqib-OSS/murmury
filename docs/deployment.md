---
title: Deployment overview
description: Roll Murmury out to a team or a company, from a pilot to every computer, with the decisions IT and security need to make.
---

# Deployment overview

Murmury is a desktop app. There is no Murmury server to run and no Murmury account: each computer talks only
to the AI service, the sources and the speech model download you allow. A rollout is three decisions and one
settings file.

## The decisions

| Decision | Options | Where it is set |
|---|---|---|
| **Which model writes the answers** | A cloud service with a company key, a model on each computer, or your own server | `provider`, `address`, `model` in [managed settings](managed-settings.md) |
| **Which documents and tools it may read** | The documents people add, plus the MCP servers you list or allow | `mcp_servers` in managed settings; [Sources](sources.md) |
| **What may leave the company** | The model's address, the sources, and optionally Murmury's website | `block_outside_requests`; [Network and firewall](network.md) |

A fourth, for teams that use agents: whether other apps on the computer may follow the call (`mcp_server`,
next release). See [Other apps follow the call](mcp-server.md).

## A typical rollout

### 1. Pilot

Pick a few people who are on many calls (sales, customer success, founders). Install the app by hand
([Install](install.md)), connect it to the model you plan to use, and try it on real calls for a week. Collect
the questions it missed and the documents people wished it had.

### 2. Choose the model

For company documents, use a paid API key under a company account, a model on each computer, or your own
server. Avoid free tiers: some may use what is sent to improve their models. See
[AI services](ai-services.md#what-each-service-receives) and [Your own model server](own-model-server.md).

### 3. Write the managed settings

Start from this and adjust:

```json
{
  "provider": "custom",
  "address": "https://llm.example.com/v1",
  "model": "qwen3-32b",
  "ca_bundle": "/Library/Application Support/Murmury/company-ca.pem",
  "locked": true,
  "block_outside_requests": true,
  "mcp_servers": {
    "handbook": {"url": "https://mcp.example.com/mcp"}
  }
}
```

Test it on one computer without installing it: set `MURMURY_MANAGED_CONFIG` to the file's path and start
Murmury from a terminal. The Organization page (next release) or the setup screen shows what was applied, and
any error.

### 4. Deploy

| Platform | Tool | How |
|---|---|---|
| macOS | Jamf Pro, Microsoft Intune, Kandji, any MDM | The app as a package, and a [configuration profile](managed-settings.md#macos-a-configuration-profile) for `dev.murmury.app` |
| Windows | Intune, Group Policy, Configuration Manager | The app folder, and the [registry value](managed-settings.md#windows-group-policy-or-intune) `HKLM\SOFTWARE\Policies\Murmury\Settings` |
| Linux | Your configuration management | `/etc/murmury/managed.json`, owned by root |

The configuration profile and the registry value come with the next release; Murmury 0.2 reads a file. See
[Managed settings](managed-settings.md#versions).

On macOS, each person approves **Screen & System Audio Recording** once; macOS does not let an MDM grant it
silently. A Privacy Preferences Policy Control profile can let standard users approve it themselves. Murmury's
bundle identifier is `dev.murmury.app`.

### 5. Tell people what to do

Each person still:

- signs in to the sources that need an account, on the Sources page;
- adds a key, if the service needs one per person and you did not give one with `MURMURY_CUSTOM_API_KEY`;
- tells the other side of a call that an assistant is listening, where the law asks for it.

Share [Quickstart](quickstart.md) and [The call window](call-window.md).

## What IT does not need to run

- No Murmury server, database or account system.
- No special proxy setup: Murmury's connections honour the standard `HTTPS_PROXY`, `HTTP_PROXY` and `NO_PROXY`
  environment variables, and the `ca_bundle` setting trusts your internal certificate authority.
- No data retention policy for Murmury itself: it saves no transcript, no answer and no audio. See
  [Security and privacy](security.md).

## Checklist

- [ ] Model chosen, and its terms read for how API data is handled
- [ ] Managed settings tested with `MURMURY_MANAGED_CONFIG`
- [ ] Settings deployed (profile, registry or file) and checked on one computer
- [ ] Firewall allows the model's address, your MCP servers and the one-time speech model download (see [Network and firewall](network.md))
- [ ] People told how to sign in to sources and when to tell others on a call

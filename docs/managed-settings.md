---
title: Managed settings
description: Fix Murmury's AI service, sources and outside requests for every computer, with a macOS configuration profile, Group Policy, Intune or a file.
---

# Managed settings

A company's IT department can fix Murmury's settings for everyone: the AI service and model, the document
sources, whether other apps may follow a call, and whether Murmury may contact anything outside the company.
Murmury reads them the way other desktop apps read policy, from a place only an administrator can write.

In Murmury, the **Organization** page (home screen, sidebar) shows what it found, where, and what each setting
fixes. Settings that exist but cannot be read stop every AI service until they are fixed, and the page says why:
a typo never sends documents to a cloud service by accident.

## Versions

> **Next release:** The configuration profile, the registry value, `%ProgramFiles%` on Windows, the
> `mcp_server` key and the Organization page come with the next version of the app.

Murmury 0.2 reads one file, with the same keys except `mcp_server`:

| System  | Murmury 0.2 |
|---------|-------------|
| macOS   | `/Library/Application Support/Murmury/managed.json` |
| Windows | `%ProgramData%\Murmury\managed.json` |
| Linux   | `/etc/murmury/managed.json` |

If you roll out 0.2 on Windows, create `%ProgramData%\Murmury` as an administrator and remove write access
for users on that folder, because by default any user can create files under `%ProgramData%`. When you move
to the next release, deploy the registry value below instead: the next release refuses a file in
`%ProgramData%`.

## Where Murmury looks

Murmury reads the **first** of these it finds. Values are not merged.

| System  | First | Then |
|---------|-------|------|
| macOS   | A configuration profile for the preference domain `dev.murmury.app` (in `/Library/Managed Preferences`) | `/Library/Application Support/Murmury/managed.json` |
| Windows | Registry value `HKEY_LOCAL_MACHINE\SOFTWARE\Policies\Murmury`, `Settings` (`REG_SZ`), holding JSON | `%ProgramFiles%\Murmury\managed.json` |
| Linux   | `/etc/murmury/managed.json` | |

Earlier versions read `%ProgramData%\Murmury\managed.json`. Any user can write in `%ProgramData%`, so a file
there could point Murmury at someone else's server. Murmury no longer reads it: if it is the only one found,
every AI service stops and the Organization page says where to move it.

To try settings without installing them, point the `MURMURY_MANAGED_CONFIG` environment variable at a JSON file.

## The settings

```json
{
  "provider": "custom",
  "address": "https://llm.example.com/v1",
  "model": "qwen3-32b",
  "allowed_providers": ["custom"],
  "ca_bundle": "/Library/Application Support/Murmury/company-ca.pem",
  "locked": true,
  "block_outside_requests": true,
  "mcp_servers": {"handbook": {"url": "https://mcp.example.com/mcp"}},
  "mcp_server": {"enabled": false}
}
```

| Key | Required | What it does |
|-----|----------|--------------|
| `provider` | yes | The AI service everyone uses: `anthropic`, `openai`, `gemini`, `xai`, `groq`, `mistral`, `openrouter`, `ollama`, `lm-studio` or `custom` (the company's own OpenAI-compatible server). |
| `address` | for `custom` | The server's address, like `https://llm.example.com/v1`. |
| `model` | no | The model chosen first. |
| `allowed_providers` | no | The services people may pick. Default: only `provider`. |
| `locked` | no | Default `true`: people cannot change the service or its address. |
| `ca_bundle` | no | The company's certificate authority, for an `https://` server with an internal certificate. |
| `block_outside_requests` | no | Default `true`: Murmury contacts nothing outside the company (the suggested-models list, source icons). |
| `mcp_servers` | no | The MCP document servers everyone reads, same shape as `mcpServers` in [`mcp.json`](mcp-json.md). People cannot add others. |
| `mcp_server` | no | Other apps following the call: `{"enabled": false}` turns it off; `{"tools": ["call_status"]}` limits what they may use. |

Keys Murmury does not know are listed on the Organization page as ignored, so a misspelling is visible.

## macOS: a configuration profile

Upload this as a custom profile in Jamf Pro, Intune (macOS custom configuration), Kandji or any MDM, after
changing the settings and the two `PayloadUUID` values (`uuidgen` makes new ones). The keys inside the
`dev.murmury.app` payload are the JSON keys above; lists are arrays and objects are dictionaries.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>PayloadType</key><string>Configuration</string>
  <key>PayloadVersion</key><integer>1</integer>
  <key>PayloadIdentifier</key><string>com.example.murmury</string>
  <key>PayloadUUID</key><string>REPLACE-WITH-A-UUID</string>
  <key>PayloadDisplayName</key><string>Murmury</string>
  <key>PayloadScope</key><string>System</string>
  <key>PayloadContent</key>
  <array>
    <dict>
      <key>PayloadType</key><string>dev.murmury.app</string>
      <key>PayloadVersion</key><integer>1</integer>
      <key>PayloadIdentifier</key><string>com.example.murmury.settings</string>
      <key>PayloadUUID</key><string>REPLACE-WITH-ANOTHER-UUID</string>
      <key>provider</key><string>custom</string>
      <key>address</key><string>https://llm.example.com/v1</string>
      <key>model</key><string>qwen3-32b</string>
      <key>block_outside_requests</key><true/>
      <key>mcp_server</key>
      <dict>
        <key>enabled</key><false/>
      </dict>
    </dict>
  </array>
</dict>
</plist>
```

To check a Mac: `defaults read "/Library/Managed Preferences/dev.murmury.app"`, then open Murmury's
Organization page. A profile scoped to a user lands in `/Library/Managed Preferences/<user>/`; Murmury reads it
when there is none for the computer.

## Windows: Group Policy or Intune

The policy is one string value holding the JSON. With Group Policy Preferences, Intune (a PowerShell script or a
custom setting) or a `.reg` file:

```powershell
$settings = '{"provider": "custom", "address": "https://llm.example.com/v1", "model": "qwen3-32b"}'
New-Item -Path "HKLM:\SOFTWARE\Policies\Murmury" -Force | Out-Null
Set-ItemProperty -Path "HKLM:\SOFTWARE\Policies\Murmury" -Name "Settings" -Value $settings -Type String
```

To check a PC: `reg query HKLM\SOFTWARE\Policies\Murmury /v Settings`, then open Murmury's Organization page.

## Linux

Put the JSON in `/etc/murmury/managed.json`, owned by root and not writable by others.

## What stays with each person

Keys and sign-ins to document sources stay in each person's Keychain or Credential Manager: managed settings
never hold secrets. A key for the company's own server can also come from the `MURMURY_CUSTOM_API_KEY`
environment variable.

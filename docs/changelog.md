---
title: Changelog
description: What changed in each version of Murmury, and what is coming in the next release.
---

# Changelog

Downloads and checksums are on [GitHub Releases](https://github.com/GianlucaBave/murmury/releases).

## Next release

In the source code on GitHub, not in the downloadable app yet.

**Control center.** The home screen gets a sidebar with five pages: Calls, Sources, Apps, Model and
Organization.

- **[Sources](sources.md):** add MCP servers by address or JSON, or pick a ready one (Microsoft Learn, Notion);
  sign in to a server in the browser; choose what Murmury looks up before each call; each source's icon.
- **[Apps](mcp-server.md):** whether other apps may follow the call, and the apps you allowed, with Remove.
- **Model:** the AI service, the connection and the answer model, on their own page.
- **[Organization](managed-settings.md):** what IT fixed, where it came from, and any error. Read-only.

**Other apps follow the call.** Murmury is an MCP server for apps on the same computer, such as Claude Code,
Cursor or n8n. They can read the questions and answers, and, if you allow it, the transcript, add material and
ask Murmury questions. Off by default; you allow each app. One line in the call window shows who is reading. See
[Other apps follow the call](mcp-server.md).

**Managed settings, the way IT deploys policy.** A macOS configuration profile for `dev.murmury.app`, or the
registry value `HKLM\SOFTWARE\Policies\Murmury\Settings` set by Group Policy or Intune. On Windows the file moves
to `%ProgramFiles%`; a file in `%ProgramData%` is refused, because any user can write there. A new key,
`mcp_server`, controls other apps. See [Managed settings](managed-settings.md).

**Saved web pages as call material.** Add a page saved from the browser (`.html`, `.htm`): Murmury keeps its
title, headings, paragraphs, lists and tables, and leaves out scripts, styles, icons, menus and the site's
header and footer. See
[Documents and call material](documents.md).

## 0.2.0, 12 December 2026

The first version a company can roll out.

- **Your own server:** any OpenAI-compatible server (vLLM, TGI, LiteLLM, Ollama), with an optional key.
- **Managed settings:** one `managed.json` locks the service and address, preselects the model, trusts the
  company's certificate authority and stops requests to Murmury's website. A file that cannot be read stops
  every service.
- **Documents through MCP, read-only,** listed in `mcp.json`, with each person's own credentials.
- **Windows 10 and 11 (beta).**
- **See the cited passage:** click a source to open the PDF page or the notes section.
- **Global shortcuts** on macOS.
- **More formats:** CSV and TSV, RTF, OpenDocument text.
- The window remembers where you left it; a reminder to tell others on the call; clearer audio helper errors.

## 0.1.5, 10 November 2026

- A local model on another computer: Ollama or LM Studio at any address.
- **Copy all** copies every card as Markdown.

## 0.1.4, 5 November 2026

- A cleaner start.

## 0.1.3, 4 November 2026

- Local models with Ollama and LM Studio, with no key.

## 0.1.0 to 0.1.2, 3 November 2026

- The first public versions for macOS.

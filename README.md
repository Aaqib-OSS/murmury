<p align="center">
  <img src="docs/assets/banner.png" alt="Murmury: a small elf for big calls. Live answers from your own documents, hidden from screen sharing." width="100%">
</p>

<h1 align="center">The open-source AI harness for calls</h1>

<p align="center">
  Your call's audio, your model, your documents.<br>
  Live answers with their source during Zoom, Meet and Teams calls, in a window screen sharing doesn't capture.<br>
  For Mac and Windows. The open-source Cluely alternative.
</p>

<p align="center">
  <a href="https://github.com/GianlucaBave/murmury/releases/latest/download/Murmury.dmg"><img src="https://img.shields.io/badge/Download_for_Mac-Murmury.dmg-1fa463?style=for-the-badge&logo=apple&logoColor=white" alt="Download Murmury for Mac"></a>
  <a href="https://github.com/GianlucaBave/murmury/releases/latest/download/Murmury-Windows.zip"><img src="https://img.shields.io/badge/Download_for_Windows-Murmury.zip-1fa463?style=for-the-badge&logo=windows&logoColor=white" alt="Download Murmury for Windows"></a><br>
  <sub>If Murmury helps you, a ⭐ helps others find it.</sub>
</p>

<p align="center">
  <a href="https://github.com/GianlucaBave/murmury/releases/latest"><img src="https://img.shields.io/github/v/release/GianlucaBave/murmury?color=1fa463&label=release" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0-1fa463" alt="License: GPL-3.0"></a>
  <img src="https://img.shields.io/badge/macOS-Apple%20Silicon-0e2a1d" alt="macOS, Apple Silicon">
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0e2a1d" alt="Windows 10 and 11">
  <a href="https://github.com/GianlucaBave/murmury/stargazers"><img src="https://img.shields.io/github/stars/GianlucaBave/murmury?style=social" alt="GitHub stars"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#privacy-and-screen-sharing">Privacy</a> ·
  <a href="#for-developers">For developers</a> ·
  <a href="#roadmap">Roadmap</a> ·
  <a href="https://murmury.pages.dev">Website</a>
</p>

<p align="center">
  <img src="docs/assets/demo.gif" alt="A real recording: a voice asks how long the runway is; within about a second the Murmury window answers that there are about 15 months of runway, with three facts each citing q3-review.md." width="720">
  <br><sub>A real recording: the question comes through the speakers, the answer streams from <a href="docs/demo/q3-review.md"><code>docs/demo/q3-review.md</code></a>.<br>Recorded with <code>--show-in-screenshots</code>: without it, the window doesn't appear in recordings at all.</sub>
</p>

<table>
<tr>
<td width="33%" align="center" valign="top">
<img src="docs/assets/elf-paper.png" height="140" alt="">
<h3>Answers from your documents</h3>
PDF, Excel, LibreOffice Calc (.ods), Word, PowerPoint, LibreOffice Writer (.odt), iCalendar (.ics), transcripts (.vtt, .srt), saved web pages (.html) and notes. Every line names its source: page, sheet, cell, time. If your documents don't say, the window says so instead of guessing.
</td>
<td width="33%" align="center" valign="top">
<img src="docs/assets/elf-sly.png" height="140" alt="">
<h3>Hidden from screen sharing</h3>
You see the answers, the others see your slides. Measured, not promised: 0 px of the window in ScreenCaptureKit, <code>screencapture</code> and CGWindowListCreateImage.
</td>
<td width="33%" align="center" valign="top">
<img src="docs/assets/elf-whisper.png" height="140" alt="">
<h3>Private by design</h3>
Speech is transcribed on your computer with Whisper. No bot joins the call and nothing is saved. With Ollama or LM Studio on your computer, nothing leaves it at all.
</td>
</tr>
</table>

**A harness, not another AI.** Murmury is an audio harness for calls: it takes the call's audio, transcribes
it on your computer, runs the real questions through the model you choose with the documents you trust, and
brings the answer back while the call is still going. Swap the model or the documents any time.

**Your AI, your choice.** Use your own key for Claude, OpenAI, Gemini, Grok (xAI), Groq, Mistral or
OpenRouter, a model you run yourself on your computer or another one through Ollama or LM Studio, or your
company's own OpenAI-compatible server.
Gemini, Groq and OpenRouter have free tiers; local models cost nothing.

**Free and open source** (GPL-3.0).

## Quick start

1. **Download** [Murmury.dmg](https://github.com/GianlucaBave/murmury/releases/latest) and drag it to
   Applications. Needs a Mac with Apple Silicon (M1 or newer) and macOS 13 or later.
2. **Open it once from Settings.** The first time, macOS asks you to confirm:
   System Settings, Privacy & Security, "Open Anyway". Then allow **Screen & System Audio Recording**.
3. **Start a call.** Add your documents, pick an AI service (or Ollama / LM Studio), press
   **Start Listening**. The speech model (about 1.6 GB) downloads the first time.

**On Windows 10/11 (64-bit):** download
[Murmury-Windows.zip](https://github.com/GianlucaBave/murmury/releases/latest/download/Murmury-Windows.zip),
right click, Extract All, and double click `Murmury.exe` in the `Murmury` folder. The
first time, SmartScreen says "Windows protected your PC": More info, Run anyway. The speech model (about
460 MB) downloads the first time you press Start Listening.

**Try it without a call:** start Murmury with [`docs/demo/q3-review.md`](docs/demo/q3-review.md) as the
document, press Start Listening, then run `zsh docs/demo/ask.sh`: a voice asks three questions through your
speakers, the way the other side of a call would.

It works with any call app and any material: a business plan before an investor call, a product spec
before a customer demo, a contract before a negotiation. Diagrams and the full walkthrough:
[`docs/architecture.html`](docs/architecture.html).

Prefer the source? See [For developers](#for-developers).

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/arch-dark.png">
  <img src="docs/assets/arch-light.png" alt="Architecture: audiotap captures the Mac's audio output with ScreenCaptureKit as 16 kHz float32 PCM; listen.py cuts it into utterances and transcribes them with mlx-whisper on the Apple GPU; pipeline.py runs a fast question check and the answer stream in parallel, sending only the line and the documents over HTTPS to the AI service you chose; app.py shows the answer in a window excluded from screen capture." width="100%">
</picture>

- **No bot joins the meeting.** Audio is read inside macOS with ScreenCaptureKit, so nothing
  appears in the call: no "Recording" badge, no extra participant.
- **Headphones or speakers both work.** The other side's audio is captured digitally before it
  reaches your output device.
- **Only their questions trigger an answer.** The live loop listens to the Mac's audio output; your
  microphone never starts an answer.
- **Audio never leaves the Mac.** Transcription runs locally; only the text of a question goes to
  the model, together with your documents.
- **Answers come from your documents only.** Every bullet names its source (section, table, sheet
  and cell). If the documents do not answer the question, the window says so instead of guessing.
  Click a source to check it: a PDF opens at the cited page, notes at the cited section with the line
  highlighted, in a small viewer that screen sharing does not show either.

## Privacy and screen sharing

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/share-dark.png">
  <img src="docs/assets/share-light.png" alt="Your screen shows the slides and the Murmury window; what the others see on Zoom, Meet or Teams shows only the slides. Measured: 0 pixels of the window in ScreenCaptureKit, screencapture and CGWindowListCreateImage." width="100%">
</picture>

- Nothing is saved: transcripts and answers live in memory and disappear on exit. Saved calls keep only
  names, document locations and settings.
- Audio never leaves the Mac. Only the text of a question goes to the AI service you chose, with your
  documents, on your own account. Free tiers (Gemini, OpenRouter's free models) may use it for training.
  With Ollama or LM Studio on this Mac nothing leaves the Mac at all; if you point them at another computer,
  the question and your documents go to that computer (see below).
- Tell the other participants that an assistant takes notes where the law asks for it. In the EU and in
  Switzerland, transcribing someone's voice without telling them is a legal risk.
- Do not use it in exams, tests or job interviews.

The window is excluded from screen capture through macOS (`NSWindowSharingNone`). Check it on your Mac:

```bash
uv run --with pillow --with numpy python scripts/check_hidden.py
```

It shows a box set up like Murmury's window next to an ordinary one and captures the screen with
ScreenCaptureKit (what Zoom, Meet and Teams use), `screencapture` and CGWindowListCreateImage, twice: first
with the box's hiding switched off, where it must show up (so the test can see it), then switched on. On macOS
26.6.2 (6 November 2026) the box was visible in all three captures with hiding off (93,017 px in
ScreenCaptureKit) and 0 pixels in all three with hiding on, while the ordinary box stayed visible. Run it
again after each macOS update.

## Measured (7 October 2026, MacBook Pro, Apple Silicon)

End to end, from the moment a question finishes playing to text in the answer area, three spoken
test lines played through the Mac's audio:

| Case | First text | Full answer |
|---|---|---|
| New question, live answer (Claude Sonnet 5.5) | 0.64-0.80 s | 2.1-2.4 s |
| Expected question, answer prepared before the call | 0.50 s | live version at 2.1 s |
| Not a question (small talk) | dropped at 0.24 s | |

Why it is fast: the speech is transcribed while the person is still speaking, so when they stop the
text is usually ready; the question check (Claude Haiku 4.5, about 0.5-0.7 s) runs in parallel with the
answer, which starts at once and is dropped if the line was not a question.

Question check, calibrated on 12 lines (7 requests, 5 non-requests, including follow-ups without a
question mark): 12 of 12 correct on two runs.

Cost with Claude Sonnet 5.5 and an 84k-token document set: about $0.43 to cache the documents for an
hour, about $0.024 per question, and about $0.6 to prepare 25 expected answers before the call.

## For developers

<details>
<summary><b>Run from source</b>: requirements, setup and command-line options</summary>

```bash
git clone https://github.com/GianlucaBave/murmury && cd murmury
swiftc -O audiotap/main.swift -o audiotap/audiotap -framework ScreenCaptureKit -framework AVFoundation -framework CoreMedia
uv run python -m copilot.app
```

### Requirements

- macOS 13 or later on Apple Silicon (tested on macOS 26, arm64)
- Xcode command line tools (`swiftc`)
- [uv](https://docs.astral.sh/uv/)
- An API key for one AI service, chosen on the setup screen (`copilot/providers.py`): Anthropic, OpenAI,
  Google Gemini, xAI, Groq, Mistral or OpenRouter. No key for a local model: start Ollama
  (`localhost:11434`) or LM Studio's server (`localhost:1234`) and give the model a long context length,
  or long documents are cut (Murmury warns you when that happens). Measured on an M5 with 24 GB, Ollama
  0.40.14, a 27,000-token document and a 32k context: `gemma3:12b` (8.2 GB) and `qwen3:8b` (5.2 GB) showed
  the first text 0.3-0.5 s after the question and the full answer in 4-10 s; reading the documents the first
  time took 89-99 s. `gemma3:12b` gave the most faithful answers; `llama3.2:3b` was fast but made up
  numbers. Speech recognition downloads its model (about 1.6 GB) on the first run; after that everything works
  offline. The **Connection** row stores it in the macOS Keychain
  (or reads `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `XAI_API_KEY`, `GROQ_API_KEY`,
  `MISTRAL_API_KEY`, `OPENROUTER_API_KEY`), lists the service's models with a free call and preselects the
  suggested one (`models.json` on the site, read once a day, with built-in patterns as fallback). Anthropic
  goes through its own SDK with prompt caching and can prepare answers before the call; the others share
  `copilot/openai_copilot.py` (OpenAI chat format, the answer says SKIP for a line that is not a question).
  Never commit a key.

#### A local model on another computer

Ollama and LM Studio talk to this Mac by default. If a bigger machine (a Mac mini or Mac Studio with lots of
memory, a PC with a GPU) runs the model, choose Ollama or LM Studio on the setup screen and type that
machine's address in the **Connection** row, for example `http://mac-mini.local:11434`, then press Return.
The model list and the answers come from that machine. Leave the field empty to use this Mac. Only
`http://` and `https://` addresses are accepted, a trailing slash is ignored, and `/v1` is added if you leave
it out. Transcription stays on your Mac; only the question text and your documents go to the other computer.
From the command line: `uv run python -m copilot.app --provider ollama --address http://mac-mini.local:11434`.

Ollama listens only on `localhost` by default. On the other computer, open it to the network with
`OLLAMA_HOST=0.0.0.0 ollama serve` (the Ollama app: set `OLLAMA_HOST` to `0.0.0.0` and restart it).
Do this only on a network you trust: anyone who can reach that port can use the server, and Ollama has no
login. You can try it on one computer: start Ollama that way and enter your own Mac's name, `http://<name>.local:11434`.

#### Your company's own server

A company that runs its own model (vLLM, TGI, LiteLLM, Ollama or any server that speaks the OpenAI chat
format, on its own machines or in a data centre it rents) chooses **Your own server · OpenAI-compatible** and
enters the server's address, like `https://llm.example.com/v1`. If the server asks for a key or token, press
**Add key**: it is kept in the credential store, or read from `MURMURY_CUSTOM_API_KEY`. Transcription stays on
the computer; the question text and the documents go only to that server.

IT can fix this for everyone the way it sets policy for other apps. Murmury reads the first of these it finds:

| System  | Where |
|---------|-------|
| macOS   | a configuration profile for the `dev.murmury.app` domain (Jamf, Intune, Kandji, any MDM), else `/Library/Application Support/Murmury/managed.json` |
| Windows | the registry value `HKLM\SOFTWARE\Policies\Murmury\Settings` with the JSON below (Group Policy, Intune), else `%ProgramFiles%\Murmury\managed.json` |
| Linux   | `/etc/murmury/managed.json` |

Each needs an administrator to write, so a program running as the person cannot change them. The **Organization**
page shows what was found, where, and what it fixes. [docs/managed-settings.md](docs/managed-settings.md) has a
ready configuration profile, a registry file and every key.

```json
{
  "provider": "custom",
  "address": "https://llm.example.com/v1",
  "model": "qwen3-32b",
  "ca_bundle": "/Library/Application Support/Murmury/company-ca.pem"
}
```

With this file the setup screen offers only that server, its address cannot be changed, and Murmury sends no
request to murmury.pages.dev (the suggested-models list). Optional keys: `allowed_providers` (a list of the
services people may pick, default only `provider`), `locked` (default `true`) and `block_outside_requests`
(default `true`). `ca_bundle` is the company's certificate authority for an `https://` server with an internal
certificate. Settings that exist but cannot be read stop every service and say why on the setup screen, so a
typo never sends documents to a cloud service. A `managed.json` in `%ProgramData%`, where earlier versions looked,
now stops every service too and says where to move it, because any user can write there. To try a file without installing it, point
`MURMURY_MANAGED_CONFIG` at it.

#### Your company's documents through MCP

Murmury can read context from MCP servers before a call: a shared folder, SharePoint, mail, a wiki, whatever
the company already exposes through the [Model Context Protocol](https://modelcontextprotocol.io). It is
read-only: Murmury reads resources, and calls a tool only when the server marks it read-only
(`readOnlyHint`), so it cannot write, send or delete anything. Each person connects with their own
credentials, so a call sees only what they may already see. What it reads stays in memory and becomes call
material next to the documents you dropped.

The easiest way is the **Sources** page, in the sidebar of Murmury's home screen. Paste a server's address or
its JSON (as other MCP apps take it), or add a ready one: **Microsoft Learn** needs no account, **Notion** asks
you to sign in. Each server shows its icon, whether it connects and what Murmury can read from it; a token you
paste goes to the credential store, never into the file, and a server that runs a program on your computer is
added only after you confirm it. Servers set by your organization are shown but cannot be removed.

**Signing in.** When a server needs an account, its row shows **Sign in**: your browser opens, you sign in there
(never in Murmury), and the tokens go to the credential store and are refreshed when they expire. This is the MCP
authorization flow other MCP apps use (OAuth with PKCE, the answer coming back to `http://127.0.0.1`). Murmury
registers itself when the server allows it, as Notion does. Servers whose company must register the app first,
such as Microsoft 365 or Google Workspace, take a client ID from IT: `"oauth": {"clientId": "...",
"clientSecret": "${keychain:...}"}` on the server, in `mcp.json` or in `managed.json` for everyone. When a server
searches rather than lists documents, Murmury asks what to look up before each call and uses only a tool the server
marks read-only. `"icon"` on a server names the website whose icon to show, when the server gives none.

Under the hood the servers live in `mcp.json`, in the shape other MCP apps use (macOS
`~/Library/Application Support/Murmury/mcp.json`, Windows `%APPDATA%\Murmury\mcp.json`, Linux
`~/.config/murmury/mcp.json`):

```json
{
  "mcpServers": {
    "handbook": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/Users/me/Handbook"],
      "tools": [{"name": "read_text_file", "arguments": {"path": "/Users/me/Handbook/pricing.md"}, "title": "Pricing"}]
    },
    "wiki": {
      "url": "https://mcp.example.com/mcp",
      "headers": {"Authorization": "Bearer ${keychain:wiki-token}"}
    }
  }
}
```

For each server Murmury reads every resource it lists, the resources named in `"resources"` (URIs), and the
output of the tools named in `"tools"`. `${env:NAME}` takes a value from the environment and
`${keychain:NAME}` from the credential store (service `murmury-connectors`, account `mcp:NAME`), so no token
sits in the file. At most 50 resources and 300,000 characters per server; anything beyond that is left out with a
warning. IT can list the servers for everyone as `"mcp_servers"` in `managed.json` (same shape as
`"mcpServers"`); when the file is locked, people's own `mcp.json` is ignored.

#### Other apps follow the call

Murmury is also an MCP server for apps on the same computer: Claude Code, Cursor, n8n or your own agent can read
the questions and answers while you are on a call, and, if you allow it, add material and ask Murmury questions.
On the **Apps** page of the home screen, turn on **Other apps can follow the call** and press **Copy settings**;
the page also lists the apps you allowed, with Remove. Off by default, you
allow each app, and IT can turn it off in `managed.json`. See [docs/mcp-server.md](docs/mcp-server.md).

### Setup

```bash
swiftc -O audiotap/main.swift -o audiotap/audiotap -framework ScreenCaptureKit -framework AVFoundation -framework CoreMedia
```

```bash
uv sync
```

The first run asks for **Screen & System Audio Recording** (System Settings > Privacy & Security).
Grant it to the app you launch the copilot from. The speech model (about 1.6 GB) downloads on first use.

### Use it

```bash
uv run python -m copilot.app
```

1. **Your calls.** The app opens on the list of saved calls; press **+** for a new one. Each call keeps
   its documents (where they are, never a copy), description and settings; it is kept when you go back,
   start listening or press **Save**.
2. **The call.** Drop the documents (PDF, Excel, text), describe the call in a sentence or two ("a seed
   pitch to two investors who read our deck"), let it suggest names the transcription should get right,
   then pick an **AI service**, paste its API key (stored in the macOS Keychain) and press
   **List models**: the list comes from the service, so new models appear without an update.
3. **Answer style.** Format (*Talking points*: short sentences to say; *Key facts*: label and figure;
   *Script*: the whole answer to read), length, tone, language, sources, and your own rules under
   *How to answer*. A live preview shows the shape of a card.
4. **Start Listening.** The documents are prepared, the speech model loads (about 20 seconds; the first
   time it downloads about 1.6 GB), then the floating window shows one card per question, newest on
   top. Drag it anywhere, resize it from the bottom-right corner. Shortcuts: `⌥Space` type a question,
   `⌥K` clear.

Skip the setup screen by passing the documents on the command line:

```bash
uv run python -m copilot.app --docs plan.pdf model.xlsx --situation "a seed pitch to an investor" --provider anthropic
```

Keys can also come from the environment: `MURMURY_ANTHROPIC_API_KEY` (or `ANTHROPIC_API_KEY`),
`OPENAI_API_KEY`, `GEMINI_API_KEY`, `XAI_API_KEY`, `GROQ_API_KEY`, `MISTRAL_API_KEY`, `OPENROUTER_API_KEY`.

Live transcription only, in the terminal:

```bash
uv run python -m copilot.listen system
```

</details>

<details>
<summary><b>Layout</b>: what each file does</summary>

| Path | What it is |
|---|---|
| `audiotap/main.swift` | Captures system audio (`audiotap system`) or the microphone (`audiotap mic`) and streams raw float32, 16 kHz mono to stdout |
| `copilot/listen.py` | Cuts the audio into utterances and transcribes them locally (mlx-whisper, `whisper-large-v3-turbo`) |
| `copilot/material.py` | Turns chosen PDF, Excel, LibreOffice spreadsheets (.ods), Word, PowerPoint, OpenDocument text (.odt), iCalendar (.ics), transcript (.vtt, .srt), web page (.html) and text files into one cached block; pages, sheets, tables, slides and turns keep their source structure |
| `copilot/answer.py` | Question check and answers through the Claude API, with the material in the prompt cache; answers prepared before the call |
| `copilot/pipeline.py` | Runs the question check and the live answer in parallel and decides what the window shows |
| `copilot/setup.py` | The setup screen: documents, kind of call, names to transcribe, model |
| `copilot/app.py` | The floating window, always on top and excluded from screen sharing |
| `copilot/viewer.py` | The source viewer: a clicked source opens at the cited PDF page or Markdown/text section, also excluded from screen sharing |
| `evals/run.py` | Test bench: fixed questions, rule checks and a model grader |
| `docs/architecture.html` | Diagrams: where each part runs, the audio path, the timeline, the window |

</details>

<details>
<summary><b>Test bench for answer quality</b></summary>

`evals/run.py` runs fixed conversations (follow-ups included) through the copilot, checks the format
rules in code (SAY length, number of lines, sources, banned terms, text the window would hide) and has
a second model grade each answer 0-2 on three criteria: answers the question, clear to a listener who
has not read the documents, accurate against the material.

```bash
uv run python -m evals.run evals/local/cases.json
```

The format of a cases file is in `evals/cases.example.json`. Keep real cases in `evals/local/`, which
git ignores. Use a subset of PDF pages to keep a run cheap: about $0.30 for 14 answers on 22 pages.

</details>

<details>
<summary><b>Build the app</b></summary>

```bash
uv run python packaging/make_icon.py
```

```bash
cd packaging && uv run pyinstaller murmury.spec --noconfirm --distpath ../dist --workpath ../build
```

The result is `dist/Murmury.app` (about 350 MB, of which 182 MB are MLX's GPU kernels). Move it to
Applications and open it from there: macOS then asks for **Screen & System Audio Recording** and
**Microphone** for Murmury itself, not for the terminal. The speech model (about 1.6 GB) downloads on
first use.

The build is signed ad hoc, not with an Apple Developer ID. On the Mac that built it, it opens normally.
Downloaded from the internet, macOS blocks it the first time: System Settings, Privacy & Security, "Open
Anyway". Signing and notarizing with a Developer ID (Apple Developer Program) removes that step.

</details>

<details>
<summary><b>Answering through Claude Code</b> (removed from the app)</summary>

No longer offered in the app (9 October 2026): Anthropic does not allow third-party products to use a
Claude subscription login without approval. `copilot/claude_code.py` stays for its SKIP gate, used by the
OpenAI-format copilot. What it measured:


`copilot/claude_code.py` sends each line to a `claude -p` process started in advance (two are kept
ready), with the documents as its system prompt, no tools and low effort. One process per line: when the
line is not a question the model replies SKIP, the card is not shown and the process is closed, so
nothing stays in a session. A process that writes nothing for 6 seconds is replaced once. There is no
separate question check: through Claude Code it took 3 to 8 s.

Measured on 8 October 2026, full 70-page plan (88k tokens cached): first text 0.9 to 1.3 s when a
process is ready, 1.30 s median and 4.04 s worst on seven lines asked back to back; a line that is not a
question is dropped in about 1.3 s. One reply out of about twenty took 37 s, which the 6-second
replacement now cuts short.

Check Anthropic's terms before offering this in software you distribute: products built for others are
expected to use API keys rather than a Claude subscription login.

</details>

## Roadmap

<img src="docs/assets/elf-drill.png" align="right" height="150" alt="">

The full list, with what is done, is in [issue #10](https://github.com/GianlucaBave/murmury/issues/10). The goal
for the end of 2026: an open-source, local-first harness for calls that a company can download, run with its own
model, and connect to its own documents and tools. 0.2 brought the first part: your own server, settings IT
fixes for everyone, company documents through MCP, and the Windows app.

Now, by 31 December:
- Windows: the screen kept awake during a call ([#143](https://github.com/GianlucaBave/murmury/issues/143))
  and global shortcuts ([#144](https://github.com/GianlucaBave/murmury/issues/144)).
- A control center on the home screen: Sources and Apps are there; Model and Organization are next
  ([#201](https://github.com/GianlucaBave/murmury/issues/201)).
- Big document sets: retrieval with embeddings from the company's own server
  ([#54](https://github.com/GianlucaBave/murmury/issues/54)).
- An install guide for IT, and signed builds on macOS and Windows.

Next: shared team knowledge in a store the company owns, connectors for SharePoint, Google Drive, mail and CRMs,
and one place to decide which services, models and connectors are allowed. Later: answers in your voice,
Murmury on your phone ([#17](https://github.com/GianlucaBave/murmury/issues/17)), memory across calls
([#18](https://github.com/GianlucaBave/murmury/issues/18)) and a model tuned for call answers.

## Contributing

Issues and pull requests are welcome; [CONTRIBUTING.md](CONTRIBUTING.md) has the setup, the map of the
code, how to take an issue and the rules for AI-assisted work. We look for people who want to see Murmury
work inside companies: a first pull request is a real piece of working code with its tests, and a draft is
due within 24 hours of taking an issue. Good first steps: a
[level 2](https://github.com/GianlucaBave/murmury/issues?q=is%3Aopen+label%3A%22level+2%22+no%3Aassignee) or
[level 3](https://github.com/GianlucaBave/murmury/issues?q=is%3Aopen+label%3A%22level+3%22+no%3Aassignee) issue,
trying it with a service other than Anthropic and reporting what breaks
([#3](https://github.com/GianlucaBave/murmury/issues/3)), or improving the answer instructions in
`copilot/answer.py` and measuring the change with `evals/run.py` on your own cases
(`evals/cases.example.json` shows the format).

**Learn by contributing.** Students and newcomers: [LEARNING.md](LEARNING.md) is a path through the real
code in four tracks (tests, answer evals, desktop features, the Windows port), each with what you learn,
the files to read first and the open issues to start from. Most issues need no Mac.
Instructors: [TEACHING.md](TEACHING.md) explains how to bring a class.

## License

GPL-3.0: use it, change it, share it; any version you distribute stays open source. See [LICENSE](LICENSE).

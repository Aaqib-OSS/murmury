# Contributing to Murmury

Murmury is becoming a local-first harness that companies run with their own model, their own documents and
their own connectors. We are looking for contributors who want to push it there and see it work inside real
companies: people who take a real piece, ship it and come back for the next one. If Murmury helps you, a star
on GitHub helps others find it.

Here to learn? [LEARNING.md](LEARNING.md) walks through the code in four tracks, from tests to the Windows
port.

## What we expect

- **A real first contribution.** Your first pull request adds working code with its tests: as a rule of thumb,
  at least about 150 lines that do something, not counting blank lines. A typo, a renamed variable or a few
  tests on their own are not a first contribution. Padding a change to reach the number gets it closed.
- **A steady pace.** Open a draft pull request within 24 hours of being assigned, and push or post an
  update at least every 2 days. Without that, the issue is unassigned and opens up for someone else.
- **One step at a time.** One issue per person. Your next issue comes after your first pull request is merged,
  and the bigger pieces (connectors, the Windows build, company features) go to people who have already
  shipped one.

## Your first pull request

The tests run on macOS, Windows and Linux, so most issues need no Mac (each issue says if it does).

1. **Sign the CLA first.** Read the short [agreement](docs/CLA.md) and sign it with your GitHub account
   on [CLA Assistant](https://cla-assistant.io/GianlucaBave/murmury) (one click). Make sure the email on
   your commits is one your GitHub account knows (`git config user.email`): a commit from an unknown email
   blocks the check and the merge.
2. **Get the code and the tools.** Install [uv](https://docs.astral.sh/uv/), then:

   ```bash
   git clone https://github.com/YOUR-NAME/murmury && cd murmury
   uv sync
   ```

   (Fork the repository on GitHub first, and clone your fork.)

   On Debian or Ubuntu, the Qt widget tests also need a few system libraries that a minimal install
   doesn't have (checked on Ubuntu 24.04 and 26.04):

   ```bash
   sudo apt install libglib2.0-0t64 libgl1 libegl1 libxkbcommon0 libfontconfig1 libdbus-1-3
   ```
3. **Run the tests.** They should all pass before you change anything:

   ```bash
   MURMURY_TEST_SETTINGS=1 uv run --with pytest python -m pytest tests -q
   ```

   On Windows PowerShell: `$env:MURMURY_TEST_SETTINGS="1"; uv run --with pytest python -m pytest tests -q`
4. **Pick an issue.** Choose a [level 2](https://github.com/GianlucaBave/murmury/issues?q=is%3Aopen+label%3A%22level+2%22+no%3Aassignee)
   or [level 3](https://github.com/GianlucaBave/murmury/issues?q=is%3Aopen+label%3A%22level+3%22+no%3Aassignee)
   issue nobody has yet. Each one says which files to touch, what to check and when it's done.
5. **Claim it with a short plan.** Comment on the issue: which files you'll add or change, what you'll
   test, and when you'll open the draft. We pick the clearest plan, not the first comment. Wait until it is
   assigned to you before you write code.
6. **Open the pull request.** Run the tests again, push to a branch on your fork and open a pull request
   with "Closes #N" in the description.

## Run the app from source

You need a Mac with Apple Silicon, macOS 13 or later, [uv](https://docs.astral.sh/uv/) and the Xcode command
line tools.

```bash
git clone https://github.com/GianlucaBave/murmury && cd murmury
swiftc -O audiotap/main.swift -o audiotap/audiotap -framework ScreenCaptureKit -framework AVFoundation -framework CoreMedia
uv run python -m copilot.app
```

The first start downloads the speech model (Whisper large-v3-turbo, about 1.6 GB) and macOS asks for screen
recording permission, which is how the app hears the call's audio.

## Run the app from source on Windows

Murmury runs on Windows from source: the setup screen, document loading, transcription with
faster-whisper, the floating window hidden from screen capture, and the call's audio through the
Windows helper in `audiotap/windows/main.cpp`, which you build once (below). The end-to-end test in
a real call is tracked in [#145](https://github.com/GianlucaBave/murmury/issues/145).

You need Windows 11 (or Windows 10 version 2004 or later for window-capture exclusion), Git, [uv](https://docs.astral.sh/uv/),
and the Microsoft C++ Build Tools with the **Desktop development with C++** workload. Use an
**x64 Native Tools Command Prompt for Visual Studio** for the helper build step.

Clone the repository and install its platform-specific dependencies from PowerShell:

```powershell
git clone https://github.com/YOUR-NAME/murmury
cd murmury
uv sync
```

Run the test suite before changing anything:

```powershell
$env:MURMURY_TEST_SETTINGS = "1"
uv run --with pytest python -m pytest tests -q
```

Open the setup screen:

```powershell
uv run python -m copilot.app
```

Create and save a call, then add a PDF, a Word `.docx` file, and a text `.txt` file. Reopen the
saved call and check that its documents are still listed. These checks exercise setup and material
loading; they do not prove that call audio is being captured.

### Build the audio helper

Build the helper once, from the x64 Native Tools Command Prompt at the repository root:

```bat
cl /O2 /EHsc /std:c++17 audiotap/windows/main.cpp /Fe:audiotap/audiotap.exe ole32.lib winmm.lib
```

Then run the Windows audio-helper check while playing audio through the PC:

```powershell
uv run --with numpy python scripts/check_audiotap_windows.py
```

The check writes `audiotap-check.wav`; listen to it to confirm the captured audio and delete it
afterwards because it contains a recording. Then launch Murmury again with
`uv run python -m copilot.app` and test with a real call.

### Check that the floating window is hidden

First run the local screenshot check:

```powershell
uv run --with pillow python scripts/check_hidden_windows.py
```

Then repeat while sharing the entire screen in Meet, Zoom or Teams, with a second device or account
watching the call:

```powershell
uv run --with pillow python scripts/check_hidden_windows.py --hold 120
```

Confirm from the other device that the Murmury-style test window is absent while the control window
is visible. The GDI screenshot check alone does not prove that every meeting application's screen
share path hides the window. Record which meeting app and capture mode you tested.

### Build for Windows

One script builds the app a user downloads: `dist\Murmury-<version>-windows-x64.zip`, a folder with
`Murmury.exe` inside. It needs uv and a C++ compiler (Visual Studio Build Tools with "Desktop development
with C++", or MinGW-w64 `g++`):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
```

It builds the audio helper, the icon and the version info, runs PyInstaller with
`packaging/murmury-windows.spec`, then starts the built app in a self-check mode that loads every part of
it and transcribes a second of silence with the smallest speech model (`-SkipSpeechCheck` skips that
download). The release build comes from the same script, run by the maintainer through the hand-started
"Windows build" workflow; binaries built elsewhere are never published.

## Where things live

| Path | What |
|---|---|
| `audiotap/main.swift` | system audio and mic capture (ScreenCaptureKit) |
| `copilot/listen.py` | live listening: audio from the helper, cut into utterances |
| `copilot/stt.py` | speech to text: mlx-whisper on macOS, faster-whisper elsewhere |
| `copilot/material.py` | PDF, Excel and text into one prompt block |
| `copilot/connectors/` | read-only context connectors and keychain-backed secrets |
| `copilot/mcp_server.py` | Murmury as an MCP server: other apps on this computer read the call (off by default) |
| `copilot/pipeline.py` | question check and answer orchestration |
| `copilot/answer.py` | Anthropic answers, answer style and formats |
| `copilot/openai_copilot.py` | every OpenAI-format service |
| `copilot/providers.py` | the AI services, keys, model lists |
| `copilot/setup.py`, `copilot/app.py` | setup window and floating answer window |
| `evals/run.py` | answer-quality bench |
| `scripts/check_hidden.py` | proves the window stays out of screen capture |
| `scripts/check_hidden_windows.py` | the same check on Windows |

## Before you open a pull request

- Keep the change focused: one idea per pull request, complete and tested.
- If you touch the answer instructions, run the bench on your own cases and put the before and after scores
  in the pull request: `uv run python -m evals.run path/to/cases.json` (`evals/cases.example.json` shows the
  format; a run costs a few cents to a few tens of cents of API usage).
- If you touch the floating window, run `uv run --with pillow python scripts/check_hidden.py` on a Mac, or
  `uv run --with pillow python scripts/check_hidden_windows.py` on Windows, and say what it printed.
- Never commit API keys, your own documents or call transcripts.

## Where to start

- `level 2` and `level 3` issues are the place to start: moderate and substantial pieces that say what
  "done" looks like. `level 1` issues are small; they are for people who have already shipped a first pull
  request.
- No code needed: try Murmury with a service other than Anthropic (OpenAI, Gemini, Grok, Groq, Mistral,
  OpenRouter, Ollama, LM Studio) and report what works and what breaks in
  [#3](https://github.com/GianlucaBave/murmury/issues/3).
- Have an idea that isn't in the issues? Open an issue first, so we can agree on it before you write code.

## How to take an issue

1. Comment on the issue with a short plan: what you'll change, how you'll test it and when you'll open the
   draft. It's not first come, first served: the issue goes to the clearest plan, and when plans are close,
   to someone who has already shipped good work here. We usually assign within a day or two.
2. One issue at a time; the next one after your pull request is merged.
3. Open a draft pull request within 24 hours, and push or post an update at least every 2 days. Without that,
   the issue is unassigned and opens up again.
4. Link the issue in the pull request ("Closes #11").

Taking part in Winter of Code Social? Nothing extra to do: we add the `wocs` and level labels to your pull
request before merging it.

## Using AI tools

AI-assisted contributions are welcome, as long as you understand the change, tested it, and can explain it
in the review. Pull requests that look mass-generated, don't run, or that the author can't explain are closed.

## Contributor License Agreement

On your first pull request, CLA Assistant asks you to sign a short [agreement](docs/CLA.md) with one click.
You keep the copyright of your work; the agreement also lets the project use it under other licences.

---
title: Install
description: Install Murmury on a Mac or a Windows PC, the permissions it asks for, and how to run it from source.
---

# Install

Murmury runs on macOS and Windows. Speech is transcribed on the computer, so the first call downloads a speech
model once; after that, transcription works offline.

## Requirements

| | macOS | Windows |
|---|---|---|
| System | macOS 13 Ventura or later | Windows 10 or 11, 64-bit |
| Processor | Apple Silicon (M1 or newer) | x64 |
| Speech model | about 1.6 GB, `whisper-large-v3-turbo` on the Apple GPU (MLX) | about 460 MB, Whisper `small` on the CPU (faster-whisper) |
| Download | `Murmury.dmg` | `Murmury-Windows.zip` (beta) |

You also need one AI service: an API key for a cloud service, a model on your computer (Ollama or LM Studio),
or your company's server. See [AI services](ai-services.md).

## macOS

1. Download [Murmury.dmg](https://github.com/GianlucaBave/murmury/releases/latest) and drag Murmury to
   **Applications**.
2. Open Murmury. The app is not notarized by Apple yet, so the first time macOS blocks it. Open
   **System Settings**, **Privacy & Security**, and press **Open Anyway**.
3. Allow **Screen & System Audio Recording** when macOS asks. Murmury uses it to hear the call app's audio;
   it never records your screen. Allow the **Microphone** if you want Murmury to hear your side too.
4. The first time you press **Start Listening**, the speech model downloads (about 1.6 GB).

> **Note:** Murmury reads the call's audio inside macOS, through ScreenCaptureKit. No bot joins the meeting,
> and the call app shows no "recording" sign.

## Windows (beta)

1. Download [Murmury-Windows.zip](https://github.com/GianlucaBave/murmury/releases/latest/download/Murmury-Windows.zip).
2. Right click the file, **Extract All**, then open the `Murmury` folder and double click `Murmury.exe`.
3. The build is not signed yet. The first time, SmartScreen says "Windows protected your PC": press
   **More info**, then **Run anyway**.
4. The first time you press **Start Listening**, the speech model downloads (about 460 MB).

Murmury hears the call through WASAPI loopback, keeps keys in Windows Credential Manager, and hides its window
from screen sharing, as on the Mac.

## Check the download

Each release lists the SHA-256 of its files. To check yours:

```bash
shasum -a 256 ~/Downloads/Murmury.dmg
```

```powershell
Get-FileHash $env:USERPROFILE\Downloads\Murmury-Windows.zip -Algorithm SHA256
```

Compare the result with the release notes on [GitHub](https://github.com/GianlucaBave/murmury/releases/latest).

## Update

Download the new version and replace the old one. Saved calls, settings and keys carry over. On a Mac,
macOS may ask once to let the new version read the keys in your Keychain: press **Always Allow**.

## Run from source

For developers and for trying changes before a release. On a Mac with the Xcode command line tools and
[uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/GianlucaBave/murmury && cd murmury
swiftc -O audiotap/main.swift -o audiotap/audiotap -framework ScreenCaptureKit -framework AVFoundation -framework CoreMedia
uv run python -m copilot.app
```

When you run from source, macOS asks for **Screen & System Audio Recording** for the app you start it from,
such as Terminal. Windows steps, the build recipes and the test suite are in
[CONTRIBUTING.md](https://github.com/GianlucaBave/murmury/blob/main/CONTRIBUTING.md).

## Uninstall

Delete the app. To remove everything Murmury stored, see [Files and credentials](reference.md#files-and-credentials).

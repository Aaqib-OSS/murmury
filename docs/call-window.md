---
title: The call window
description: The floating window during a call: cards, sources, typing a question, shortcuts, and how it stays out of screen sharing.
---

# The call window

When you press **Start Listening**, Murmury reads the documents and your sources, loads the speech model, and
opens a small window that stays on top of the call app. The status line says what it is doing, then
**Listening · nothing saved**.

## Cards

Each question gets a card, newest on top; scroll for earlier ones. A card has the line to say first, up to a
few lines of facts under it, and the source at the end of each line, in the [style you chose](documents.md#answer-style).
When the material does not answer the question, the card says so.

- **Click a source** to see the cited passage in the source viewer. Screen sharing does not show the viewer
  either.
- **Copy all** copies every card, oldest first, as Markdown: each question as a heading and the answer lines as
  bullets. Paste it into your notes after the call.

## Shortcuts

| Mac | Windows | What it does |
|---|---|---|
| `⌥ Space` | `Alt+Space` | Type a question and press Enter. Murmury answers it from the material. |
| `⌥ K` | `Alt+K` | Clear the cards. |

On a Mac the shortcuts are global: they work while Zoom, Meet or Teams is in front, and the key press goes to
Murmury only. If macOS refuses a combination, the status line says so and the shortcut works while Murmury is
in front. On Windows they work while Murmury is in front.

## Move and resize

Drag the window anywhere and resize it from the bottom-right corner. The green button grows it to most of the
screen height; press it again to go back. Murmury remembers where you left it for the next call, unless that
spot is no longer on a screen.

## Hidden from screen sharing

The window and the source viewer are excluded from screen capture by the operating system. When you share
your screen in Zoom, Meet or Teams, the others see what is behind the window, not the window. If Murmury cannot
hide a window, it shows **Warning: this window may be visible when you share your screen**.

On a Mac you can check it yourself. See [Security and privacy](security.md#check-that-the-window-is-hidden).

## While the call runs

- **Your computer stays awake.** On a Mac, Murmury keeps the display and the system from sleeping until you
  quit.
- **If the audio stops**, Murmury reconnects it and says so in the status line.
- **A reminder** asks you to let the others on the call know Murmury is transcribing. Choose
  **Don't show again** to hide it.

## Other apps in the call

> **Next release:** This part is in the source code on GitHub and comes with the next version of the app.

When [other apps follow the call](mcp-server.md), one line in the window says who is reading and how much they
added, for example "2 apps reading · 1 added". Press **Show** for the list: each app, what it added, and a
button to remove an added item or to stop the app until Murmury restarts.

## Nothing is saved

The transcript, the questions and the answers stay in memory and are gone when you quit. Use **Copy all** to
keep the answers.

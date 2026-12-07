<p align="center"><img src="assets/logo.png" width="200" alt="Anki Slam logo"></p>

# Anki Slam

A fun way to make doing flashcards more exhilarating if all you want to do is something else.

Every few minutes, Anki Slam drags you into Anki to answer a flashcard. As soon as
you've answered it, you're sent straight back to whatever you were doing.

## Download

Grab the latest version for Windows, macOS or Linux from the
[Releases page](../../releases/latest). It's a single program with nothing to install;
just run it.

- **macOS:** the app isn't signed, so the first time, right-click it and choose **Open**.
- **Linux:** extract the archive, then run `./"Anki Slam"`.

## One-time setup

1. Install [Anki](https://apps.ankiweb.net/).
2. In Anki, go to **Tools → Add-ons → Get Add-ons…** and enter the code **`2055492159`**
   (this is AnkiConnect, which lets Anki Slam talk to Anki). Restart Anki.
3. **Linux only:** install `xdotool` (e.g. `sudo apt install xdotool`). Window switching
   works on X11; on Wayland it is limited by the desktop's security rules.

## Using it

1. Open Anki and leave it running in the background (minimised is fine).
2. Open **Anki Slam**, choose how often you want to be slammed, how many cards per slam,
   and which deck (or let it pick any deck with cards due).
3. Press **Start**, and get on with your work.

When a slam happens, Anki jumps to the front showing a card. Answer it (Again / Hard /
Good / Easy) and you're put back where you were. If you try to sneak away, Anki is pulled
back to the front (untick "Keep pulling me back…" if you'd rather it didn't).
Need out in an emergency? Click **Let me off** in the Anki Slam window.

Extra options for maximum stress:

- **I have to get it right:** pressing "Again" doesn't count. You stay stuck in Anki
  until you've answered enough cards correctly.
- **Block every key except Space and 1-4** (Windows only): while Anki is in front during
  a slam, all other keys are ignored, so panicked WASD / Esc presses can't do anything
  in Anki. That includes Alt+Tab, but the mouse still works and Ctrl+Alt+Del always works.
- **Sounds:** an alert when a slam starts, a buzz when you get one wrong, an alarm if you
  try to escape, and a completion sound when you're released. A heartbeat plays during
  the slam and speeds up once you get one wrong or try to escape.
- **Your own sounds:** click **Sounds folder...** and drop in files named `slam`, `wrong`,
  `angry`, `done`, `tension` or `tension_fast` (.mp3, .wav, ...) to replace the built-in
  ones. For example, put your own tense game-show music in as `tension.mp3`.

The built-in sounds are CC0 (public domain); see `sounds/CREDITS.txt`.

If no cards are due, Anki Slam leaves you alone until the next check.

Settings are saved automatically.

## Building it yourself

Pushing a tag like `v1.0.0` makes GitHub build all three versions and publish them as a
release (see `.github/workflows/build.yml`). To build locally, each version has to be
built on its own operating system:

- **Windows:** double-click `build_windows.bat` → `dist\Anki Slam.exe`
- **macOS / Linux:** run `./build_mac_linux.sh` → `dist/Anki Slam.app` (Mac) or `dist/Anki Slam` (Linux)

You can also just run it from source with `python anki_slam.py` (no extra packages needed).

The logo in `assets/` was made for this project.

## How this was made

Anki Slam was created by [Larncee](https://github.com/Larncee) together with
[Claude](https://www.anthropic.com/claude), an AI assistant made by Anthropic, using
Claude Code.

- **Larncee** came up with the idea and decided how it should work and feel: the
  slams, the "get it right" mode, the key blocking, the sounds and the tension. They
  also tested it and directed every change.
- **Claude** wrote the code, found and prepared the CC0 sound effects, designed the
  logo, and set up the builds and this GitHub repository.

The commits are co-authored to reflect this.

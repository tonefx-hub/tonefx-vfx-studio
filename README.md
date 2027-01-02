# ToneFX VFX Studio

![ToneFX HUB | VFX Studio: the next revolution in guitar tone, an open plugin platform for multi-effects](backend/tonefx_studio/splash.png)

**[⬇ Download for Windows](https://github.com/tonefx-hub/tonefx-vfx-studio/releases/latest/download/tonefx-vfx-studio-launcher.zip)**
(64-bit, 13 MB) · [All releases](https://github.com/tonefx-hub/tonefx-vfx-studio/releases) · [Linux](#from-source)

A local studio to create, build, hear and publish guitar effects (VFX format) for multi-effects pedals. It runs on your own
computer, on Linux or Windows. Underneath is the
[ToneFX VFX Effects SDK](https://github.com/tonefx-hub/tonefx-vfx-effects-sdk): the studio only shows and drives what the SDK
does, through `vfx-sdk <command> --json`.

![Effect library: create with AI, connect an agent, sync and import effects](docs/images/library.png)

The interface is in Portuguese; the button names below are quoted as they appear on screen.

## Install on Windows

1. Download [`tonefx-vfx-studio-launcher.zip`](https://github.com/tonefx-hub/tonefx-vfx-studio/releases/latest/download/tonefx-vfx-studio-launcher.zip)
   and extract all of it.
2. Open `START.bat`. A window installs Python (if there is none), the libraries and Claude Code, for the current user only. It
   needs the internet and about 1.5 GB.
3. Open **ToneFX VFX Studio** from the Start menu or the desktop.

To use it without installing, get `tonefx-vfx-studio-<version>-windows-x64-portatil.zip` (168 MB) from the
[latest release](https://github.com/tonefx-hub/tonefx-vfx-studio/releases/latest), extract all of it and open `START.bat`.

## From source

On Linux:

```sh
git clone https://github.com/tonefx-hub/tonefx-vfx-studio.git && cd tonefx-vfx-studio
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"          # installs the SDK with the emulator, preview and MIDI
cd frontend && npm install && npm run build && cd ..
tonefx-studio                    # opens http://localhost:8160
```

On Windows, in PowerShell, with [Python](https://www.python.org/downloads/windows/) 3.10 or newer,
[Git for Windows](https://git-scm.com/download/win) and [Node.js](https://nodejs.org/) installed:

```powershell
git clone https://github.com/tonefx-hub/tonefx-vfx-studio.git
cd tonefx-vfx-studio
py -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
cd frontend; npm install; npm run build; cd ..
.venv\Scripts\tonefx-studio
```

Clone into a short path, such as `C:\Users\you\tonefx-vfx-studio`: in a very deep folder Windows cannot load some of the
libraries (`DLL load failed ... filename or extension is too long`). Git is also what installs and updates the SDK. The AI
assistant finds Claude Code installed either way, `claude.exe` or the `claude.cmd` of npm.

If port 8160 is taken, use `tonefx-studio --port 8161`.

`tonefx-studio --window` opens the studio in a window of its own, without tabs or address bar, and stops it when the window is
closed. It uses the Chrome, Edge or Chromium already installed; without one, the studio opens in the default browser.

To work on the interface: `cd frontend && npm run dev` (page on :5173, the API stays on :8160).

When started with `tonefx-studio`, the studio compares the installed SDK with the commit published on `main` and, if there is a
newer one, updates it with the pip of the same Python (or uv, when pip is not available). Offline, it carries on with the
installed SDK. Use `--no-sdk-update` or `TONEFX_STUDIO_AUTO_UPDATE_SDK=0` to start without checking. Updates happen before the
server starts.

Effects are kept in `~/.local/share/tonefx-vfx-studio/workspace/effects/` (Linux) or under `%LOCALAPPDATA%\tonefx-vfx-studio`
(Windows). Change it with `--workspace` or `TONEFX_STUDIO_WORKSPACE`.

## What it does

- **Effects:** create from a template, edit the C code and the knobs, save (Ctrl+S).
- **Import an effect (`Importar efeito (.zip)`):** creates an effect from a `.zip` with `effect.c` and `manifest.json` (up to
  8 MB), such as an fx-studio export or a zipped SDK effect folder. The effect gets a new id. The code must use `vfx_effect.h`:
  projects on the older interface (`gp150_module.h`, `vfx1_module.h`) and packages of binary modules are refused, because the SDK
  does not build them.
- **Sync with the marketplace (`Sincronizar`):** when the library opens, or with the button, brings in the effects you published,
  with their source. A newer version replaces the local code only if you have not edited it. Effects you deleted here come back
  only with the button.
- **Build / Preview** (Ctrl+B) and **check**, through the SDK.
- **Preview:** the SDK renders the effect, with its knobs, over a guitar clip: the SDK's examples, a recording or your own 48 kHz WAV.
- **Testar no Pedal** (editor): builds the effect and writes it to a slot of the pedal connected by USB (GP-150/180, Pocket Master,
  GP-50, with VFX firmware). You choose the slot, and nothing installed is replaced without your yes.
- **Knobs:** edited in the `Parâmetros` tab; they live in the `params[]` block of the C code, which the SDK reads.
- **Publish:** choose **Community** (published at once) or **Verified** (reviewed), with the SDK's account (`vfx-sdk login`). The
  choice is saved in the draft, and a dry run lets you check everything before sending.
- **AI:** Claude Code works in the workspace folder, with the SDK's guide, and builds and tests before it finishes.

The studio has no login of its own: it answers only on `localhost` and refuses requests from other sites. Do not expose it to the
network.

### Test with a guitar

Compare the dry clip with the effect, move the knobs, and see the waveform, the spectrum and the spectrogram.

![Preview tab: dry clip, knobs, waveform, spectrum and spectrogram, with the knob editor on the right](docs/images/test-and-knobs.png)

### Create with AI

Describe the sound you want. The assistant writes the C code, builds it and tests it while you follow along.

You can attach reference images or instructions (any image the browser opens, pdf, txt) and one reference audio (wav, mp3, flac, ogg). Claude cannot
listen to audio: it measures the file with Python scripts it writes and runs on this computer. That is arbitrary code execution.
Set `TONEFX_STUDIO_AI_PYTHON=0` to turn it off, and read [docs/SEGURANCA-IA.md](docs/SEGURANCA-IA.md) (in Portuguese) before
running the studio as a service.

![AI assistant working on a British crunch amp, next to the C editor](docs/images/ai-assistant.png)

### Publication

The `Publicação` tab follows the live version and the Verified submissions, including decisions and the reasons for a refusal. You
can withdraw a submission under review or take the effect off the shelf. Community history is kept in the workspace from the
versions the studio has seen; Verified submissions are read back from the marketplace.

## Connect an agent through MCP

On the home screen, use **Conectar agente de IA (MCP)**, or the **MCP** button at the top of the editor. The dialog shows the command for Claude Code and the settings for Codex,
Cursor and VS Code, with the port of the running instance.

On start, the studio writes `.mcp.json` in the workspace folder with the HTTP connection and the current port. For **Claude Code**, just
run `claude` inside that folder, with the studio open, and approve the `tonefx-studio` server the first time: your own settings are not
touched. Any other client that reads `.mcp.json` works the same way. Other servers and existing settings are preserved; the local connection the studio
wrote follows port changes.

For **Claude Desktop**, use **Baixar extensão** in the same window. Then, in Claude Desktop, open Settings → Desktop app,
scroll to the end of the page and, under Extensions, click Manage. Then Advanced settings → Install Extension, choose the downloaded `.mcpb` and confirm.
The plugin upload screen is a different one and refuses this file. The extension uses the Node.js bundled with Claude Desktop
and already carries the address of this instance. If the port changes, update the address in the extension's settings or
download the package again. The studio must stay open on the same computer.

To make the file without the interface: `python -m tonefx_studio.desktop_bundle --port 8160` (saved as
`dist/tonefx-studio.mcpb`). The package holds only the local connector, not your effects or credentials.

The agent runs on the same computer and connects to `/mcp/` over Streamable HTTP, with the header `x-tonefx-studio: 1`. It can look
up the SDK and the pedals, create and edit effects, build and render tests. Publishing stays in the studio's interface. Keep the
server running while you use the agent.

With an effect open in the editor, just ask for the change: the agent finds the open effect by itself (`get_open_effect`), and what
it edits, builds or tests shows up in the editor at once. If you were typing at that moment, the editor asks which version to keep.

## Extras (optional)

What is specific to one pedal lives in extras. Today there is one, the GP-150 firmware:

- **`extras/firmware/`** (backend) and **`frontend/src/extras/firmware/`** (screen): upload the `.bin`, see the pedal, flash it.
  See the [README of that folder](extras/firmware/README.md) for what works today.

To remove an extra, delete its folders (backend and interface). The studio stays the same, without the "Extras" item when there are
none. Nothing in the core imports an extra: the interface loads them with `import.meta.glob`, and the backend loader ignores
missing folders and isolates an extra that fails.

## Layout

```
backend/tonefx_studio/   API (FastAPI), SDK bridge (sdk.py), projects, AI, sign-in and the extras loader
frontend/                interface (React + Monaco), built to frontend/dist and served by the backend
extras/                  optional parts (today: firmware)
tests/                   the API against the real SDK (builds, tests and renders an effect)
```

## Tests

```sh
pip install -e ".[dev]" && pytest          # Windows: .venv\Scripts\python -m pytest
```

The tests use a temporary folder for the studio and touch neither your workspace nor your account. On Windows, pytest may print
`Windows fatal exception: access violation` from inside unicorn (the emulator): the library handles it and the tests go on.

## Publishing a release

Set the same version in `pyproject.toml` and `backend/tonefx_studio/__init__.py`, commit, then push the tag:

```sh
git tag v0.2.0 && git push origin v0.2.0
```

`.github/workflows/release.yml` runs the tests, builds the packages (`scripts/build_release.sh`), installs them on a clean Windows
and only then publishes the release. Started by hand (Actions → Release → Run workflow), it does all of that and publishes nothing.
A tag with a hyphen (`v0.2.0-rc1`) becomes a pre-release.

## License

Copyright (C) 2026 Ricardo JL Rufino

This project is licensed under the [GNU Affero General Public License v3.0 or later](LICENSE) (`AGPL-3.0-or-later`). You may use,
study, modify and redistribute the code. If you distribute a program that contains this code or parts of it, modified or not, you
must provide the complete source code under the same license. If you modify the program and let others use it over a network, you
must offer them the source code of your version.

The effects you create with the studio are yours: the studio's license does not apply to them. The SDK, installed separately, is MIT.

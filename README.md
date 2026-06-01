# Funny Terminal

Cross-platform Python background app that plays a sound whenever Return/Enter is pressed while a terminal, VS Code, Cursor, Windsurf, or another known terminal host is foreground.

## Setup

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

The default sound path is hardcoded in `funny_terminal.py`:

```text
./faaah.mp3
```

You can change the active sound and volume from the tray/menu-bar icon. The selected sound and volume are saved locally in `funny-terminal-config.json`.

## Run

Foreground:

```sh
.venv/bin/python funny_terminal.py
```

Background:

```sh
.venv/bin/python funny_terminal.py --daemon
```

Status and stop:

```sh
.venv/bin/python funny_terminal.py --status
.venv/bin/python funny_terminal.py --stop
```

Convenience scripts:

```sh
./scripts/start-background.sh
./scripts/stop-background.sh
```

On Windows PowerShell:

```powershell
.\scripts\start-background.ps1
.\scripts\stop-background.ps1
```

Logs are written to `funny-terminal.log`.

## Tray Controls

When running normally or with `--daemon`, Funny Terminal adds a tray/menu-bar icon:

- macOS: top-right menu bar.
- Windows: notification area, possibly inside the lower-right overflow arrow.
- Linux: desktop tray/status area when supported by the desktop environment.

The menu includes:

- `Change Sound...`
- `Reset to Bundled Sound`
- `Volume Down`
- `Volume Up`
- volume presets from muted to 100%
- `Test Sound`
- `Quit Funny Terminal`

Use `--no-tray` for headless/terminal-only mode.

## Platform Notes

macOS may require Input Monitoring or Accessibility permission for Python or your terminal app.

Linux global keyboard listening generally works best on X11. Wayland sessions may block global key capture. Linux also needs one supported MP3 player installed: `mpv`, `ffplay`, `mpg123`, or `cvlc`.

Windows uses PowerShell and WPF media playback for MP3.

By default the app only plays when the foreground app/window looks like a terminal or a known editor terminal host such as VS Code, Cursor, or Windsurf. Use `--any-app` to trigger on Enter everywhere, or `--terminal-hint TEXT` to add more app/window names.

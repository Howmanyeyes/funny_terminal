# Funny Terminal

Cross-platform Python background app that plays the hardcoded `faaah.mp3` whenever Return/Enter is pressed while a terminal, VS Code, Cursor, Windsurf, or another known terminal host is foreground.

## Setup

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

The sound path is hardcoded in `funny_terminal.py`:

```text
./faaah.mp3
```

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

## Platform Notes

macOS may require Input Monitoring or Accessibility permission for Python or your terminal app.

Linux global keyboard listening generally works best on X11. Wayland sessions may block global key capture. Linux also needs one supported MP3 player installed: `mpv`, `ffplay`, `mpg123`, or `cvlc`.

Windows uses PowerShell and WPF media playback for MP3.

By default the app only plays when the foreground app/window looks like a terminal or a known editor terminal host such as VS Code, Cursor, or Windsurf. Use `--any-app` to trigger on Enter everywhere, or `--terminal-hint TEXT` to add more app/window names.

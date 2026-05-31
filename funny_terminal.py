#!/usr/bin/env python3
"""Play the bundled MP3 whenever Enter is pressed in a terminal window."""

from __future__ import annotations

import argparse
import atexit
import ctypes
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Iterable


APP_DIR = Path(__file__).resolve().parent
SOUND_PATH = APP_DIR / "faaah.mp3"
PID_PATH = APP_DIR / ".funny-terminal.pid"
LOG_PATH = APP_DIR / "funny-terminal.log"

DEFAULT_TERMINAL_HINTS = {
    "alacritty",
    "cmd.exe",
    "code",
    "code.exe",
    "co.zeit.hyper",
    "com.apple.terminal",
    "com.github.wez.wezterm",
    "com.googlecode.iterm2",
    "com.mitchellh.ghostty",
    "com.microsoft.vscode",
    "com.microsoft.vscodeinsiders",
    "conhost.exe",
    "cursor",
    "cursor.exe",
    "dev.warp.warp-stable",
    "ghostty",
    "gnome-terminal",
    "hyper",
    "iterm",
    "iterm2",
    "kitty",
    "konsole",
    "mintty.exe",
    "org.alacritty",
    "powershell.exe",
    "pwsh.exe",
    "tabby.exe",
    "terminal",
    "terminator",
    "tilix",
    "visual studio code",
    "visual studio code - insiders",
    "vscodium",
    "vscodium.exe",
    "warp",
    "wezterm",
    "windows terminal",
    "windowsterminal.exe",
    "windsurf",
    "windsurf.exe",
    "xfce4-terminal",
    "xterm",
}


class FunnyTerminalError(RuntimeError):
    pass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Play the hardcoded faaah.mp3 whenever Enter is pressed in a terminal "
            "or known editor terminal host."
        )
    )
    parser.add_argument(
        "--daemon",
        action="store_true",
        help="start detached in the background and return immediately",
    )
    parser.add_argument(
        "--stop",
        action="store_true",
        help="stop the background process started with --daemon",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="print whether the background process is running",
    )
    parser.add_argument(
        "--any-app",
        action="store_true",
        help="play on Enter regardless of the foreground app",
    )
    parser.add_argument(
        "--terminal-hint",
        action="append",
        default=[],
        help="extra foreground app/window/process text that counts as a terminal host",
    )
    parser.add_argument(
        "--debounce-ms",
        type=int,
        default=80,
        help="minimum time between plays in milliseconds",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="log foreground app checks and playback events",
    )
    return parser.parse_args()


def load_keyboard_module():
    try:
        from pynput import keyboard  # type: ignore
    except ImportError as exc:
        raise FunnyTerminalError(
            "Missing dependency: pynput. Install it with:\n"
            "  python3 -m pip install -r requirements.txt"
        ) from exc
    return keyboard


def ensure_ready() -> None:
    if not SOUND_PATH.exists():
        raise FunnyTerminalError(f"Hardcoded sound file does not exist: {SOUND_PATH}")

    load_keyboard_module()

    if not find_audio_command():
        system = platform.system().lower()
        if system == "linux":
            raise FunnyTerminalError(
                "No supported Linux MP3 player found. Install one of: mpv, ffplay, mpg123, cvlc."
            )
        raise FunnyTerminalError("No supported audio player found for this platform.")


def find_audio_command() -> list[str] | None:
    system = platform.system().lower()

    if system == "darwin" and shutil.which("afplay"):
        return ["afplay", str(SOUND_PATH)]

    if system == "windows" and shutil.which("powershell"):
        uri = SOUND_PATH.as_uri()
        script = (
            "Add-Type -AssemblyName presentationCore; "
            "$player = New-Object System.Windows.Media.MediaPlayer; "
            f"$player.Open([uri]'{uri}'); "
            "$player.Play(); "
            "Start-Sleep -Milliseconds 2600"
        )
        return ["powershell", "-NoProfile", "-Command", script]

    candidates = [
        ("mpv", ["mpv", "--no-video", "--really-quiet", str(SOUND_PATH)]),
        ("ffplay", ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(SOUND_PATH)]),
        ("mpg123", ["mpg123", "-q", str(SOUND_PATH)]),
        ("cvlc", ["cvlc", "--play-and-exit", "--intf", "dummy", str(SOUND_PATH)]),
    ]
    for binary, command in candidates:
        if shutil.which(binary):
            return command

    return None


def play_sound(verbose: bool) -> None:
    command = find_audio_command()
    if not command:
        raise FunnyTerminalError("No supported audio player found.")

    if verbose:
        print(f"Playing {SOUND_PATH}", flush=True)

    subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=os.name != "nt",
    )


def normalized_hints(extra_hints: Iterable[str]) -> set[str]:
    hints = set(DEFAULT_TERMINAL_HINTS)
    hints.update(hint.lower() for hint in extra_hints if hint.strip())
    return hints


def is_terminal_foreground(extra_hints: Iterable[str], verbose: bool) -> bool:
    hints = normalized_hints(extra_hints)
    labels = foreground_labels()

    if verbose:
        print(f"Foreground labels: {labels or ['unknown']}", flush=True)

    for label in labels:
        if any(foreground_hint_matches(label, hint) for hint in hints):
            return True
    return False


def foreground_hint_matches(label: str, hint: str) -> bool:
    lowered = label.lower()
    normalized_hint = hint.lower()

    if len(normalized_hint) <= 4:
        tokens = set(re.findall(r"[a-z0-9_.-]+", lowered))
        return normalized_hint in tokens

    return normalized_hint in lowered


def foreground_labels() -> list[str]:
    system = platform.system().lower()
    if system == "darwin":
        return macos_foreground_labels()
    if system == "windows":
        return windows_foreground_labels()
    if system == "linux":
        return linux_foreground_labels()
    return []


def macos_foreground_labels() -> list[str]:
    command = [
        "osascript",
        "-e",
        'tell application "System Events" to get name of first application process whose frontmost is true',
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=1.0, check=False)
    except (OSError, subprocess.SubprocessError):
        return []

    name = result.stdout.strip()
    return [name] if name else []


def windows_foreground_labels() -> list[str]:
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi

        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return []

        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return []

        process_query_limited_information = 0x1000
        process_vm_read = 0x0010
        handle = kernel32.OpenProcess(
            process_query_limited_information | process_vm_read,
            False,
            pid.value,
        )
        if not handle:
            return []

        try:
            buffer = ctypes.create_unicode_buffer(4096)
            size = ctypes.c_ulong(len(buffer))
            if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                return [Path(buffer.value).name, buffer.value]

            if psapi.GetModuleFileNameExW(handle, None, buffer, len(buffer)):
                return [Path(buffer.value).name, buffer.value]
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return []

    return []


def linux_foreground_labels() -> list[str]:
    labels: list[str] = []

    if shutil.which("xdotool"):
        try:
            window_id = subprocess.check_output(
                ["xdotool", "getactivewindow"],
                text=True,
                timeout=1.0,
            ).strip()
            for field in ("getwindowclassname", "getwindowname"):
                value = subprocess.check_output(
                    ["xdotool", field, window_id],
                    text=True,
                    timeout=1.0,
                ).strip()
                if value:
                    labels.append(value)
        except (OSError, subprocess.SubprocessError):
            pass

    if labels or not shutil.which("xprop"):
        return labels

    try:
        active = subprocess.check_output(
            ["xprop", "-root", "_NET_ACTIVE_WINDOW"],
            text=True,
            timeout=1.0,
        )
        window_id = active.strip().split()[-1]
        if window_id == "0x0":
            return labels
        props = subprocess.check_output(
            ["xprop", "-id", window_id, "WM_CLASS", "_NET_WM_NAME", "WM_NAME"],
            text=True,
            timeout=1.0,
        )
        labels.extend(line for line in props.splitlines() if line.strip())
    except (OSError, subprocess.SubprocessError, IndexError):
        pass

    return labels


def run_listener(args: argparse.Namespace) -> None:
    ensure_ready()
    keyboard = load_keyboard_module()
    stop_event = threading.Event()
    last_play = 0.0
    debounce_seconds = max(args.debounce_ms, 0) / 1000.0

    write_pid_file()
    install_signal_handlers(stop_event)

    print(f"funny-terminal is running with hardcoded sound: {SOUND_PATH}", flush=True)
    if not args.any_app:
        print(
            "Watching for Enter while a terminal or editor terminal host is foreground.",
            flush=True,
        )

    def on_press(key: object) -> None:
        nonlocal last_play

        if key != keyboard.Key.enter:
            return

        now = time.monotonic()
        if now - last_play < debounce_seconds:
            return

        if not args.any_app and not is_terminal_foreground(args.terminal_hint, args.verbose):
            return

        last_play = now
        play_sound(args.verbose)

    listener = keyboard.Listener(on_press=on_press)
    listener.start()

    try:
        while not stop_event.wait(0.5):
            pass
    finally:
        listener.stop()


def write_pid_file() -> None:
    PID_PATH.write_text(str(os.getpid()), encoding="utf-8")
    atexit.register(remove_pid_file)


def remove_pid_file() -> None:
    try:
        if PID_PATH.exists() and PID_PATH.read_text(encoding="utf-8").strip() == str(os.getpid()):
            PID_PATH.unlink()
    except OSError:
        pass


def install_signal_handlers(stop_event: threading.Event) -> None:
    def handle_signal(signum: int, frame: object) -> None:
        stop_event.set()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)


def read_pid() -> int | None:
    try:
        return int(PID_PATH.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def process_is_running(pid: int | None) -> bool:
    if not pid:
        return False

    if os.name == "nt":
        try:
            result = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV"],
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError:
            return False
        return str(pid) in result.stdout

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def start_daemon() -> None:
    existing_pid = read_pid()
    if process_is_running(existing_pid):
        print(f"Already running in background with PID {existing_pid}")
        return

    child_args = [sys.executable, str(Path(__file__).resolve())]
    child_args.extend(arg for arg in sys.argv[1:] if arg != "--daemon")

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    log_file = LOG_PATH.open("a", encoding="utf-8")

    creationflags = 0
    start_new_session = False
    if os.name == "nt":
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        start_new_session = True

    process = subprocess.Popen(
        child_args,
        cwd=str(APP_DIR),
        stdin=subprocess.DEVNULL,
        stdout=log_file,
        stderr=log_file,
        close_fds=os.name != "nt",
        start_new_session=start_new_session,
        creationflags=creationflags,
    )
    log_file.close()

    time.sleep(0.2)
    print(f"Started funny-terminal in background with PID {process.pid}")
    print(f"Log: {LOG_PATH}")


def stop_daemon() -> None:
    pid = read_pid()
    if not process_is_running(pid):
        print("funny-terminal is not running.")
        remove_stale_pid_file()
        return

    assert pid is not None
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], check=False)
    else:
        os.kill(pid, signal.SIGTERM)

    time.sleep(0.2)
    remove_stale_pid_file()
    print(f"Stopped funny-terminal process {pid}")


def print_status() -> None:
    pid = read_pid()
    if process_is_running(pid):
        print(f"funny-terminal is running with PID {pid}")
    else:
        print("funny-terminal is not running.")
        remove_stale_pid_file()


def remove_stale_pid_file() -> None:
    try:
        PID_PATH.unlink()
    except FileNotFoundError:
        pass


def main() -> int:
    args = parse_args()

    try:
        if args.status:
            print_status()
            return 0

        if args.stop:
            stop_daemon()
            return 0

        if args.daemon:
            ensure_ready()
            start_daemon()
            return 0

        run_listener(args)
        return 0
    except FunnyTerminalError as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

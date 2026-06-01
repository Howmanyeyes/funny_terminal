#!/usr/bin/env python3
"""Play the bundled MP3 whenever Enter is pressed in a terminal window."""

from __future__ import annotations

import argparse
import atexit
import ctypes
import json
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
DEFAULT_SOUND_PATH = APP_DIR / "faaah.mp3"
CONFIG_PATH = APP_DIR / "funny-terminal-config.json"
PID_PATH = APP_DIR / ".funny-terminal.pid"
LOG_PATH = APP_DIR / "funny-terminal.log"
DEFAULT_VOLUME = 1.0
VOLUME_STEP = 0.1
MIN_VOLUME = 0.0
MAX_VOLUME = 1.0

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


class AppState:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.sound_path = DEFAULT_SOUND_PATH
        self.volume = DEFAULT_VOLUME
        self.load()

    def load(self) -> None:
        try:
            payload = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return

        sound_path = payload.get("sound_path")
        volume = payload.get("volume")

        with self._lock:
            if isinstance(sound_path, str) and sound_path:
                self.sound_path = Path(sound_path).expanduser()
            if isinstance(volume, (int, float)):
                self.volume = clamp_volume(float(volume))

    def save(self) -> None:
        sound_path, volume = self.snapshot()
        payload = {
            "sound_path": str(sound_path),
            "volume": volume,
        }
        CONFIG_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def snapshot(self) -> tuple[Path, float]:
        with self._lock:
            sound_path = self.sound_path
            if not sound_path.exists():
                sound_path = DEFAULT_SOUND_PATH
            return sound_path, self.volume

    def set_sound(self, sound_path: Path) -> None:
        if not sound_path.exists():
            raise FunnyTerminalError(f"Sound file does not exist: {sound_path}")

        with self._lock:
            self.sound_path = sound_path
        self.save()

    def reset_sound(self) -> None:
        with self._lock:
            self.sound_path = DEFAULT_SOUND_PATH
        self.save()

    def set_volume(self, volume: float) -> None:
        with self._lock:
            self.volume = clamp_volume(volume)
        self.save()

    def adjust_volume(self, delta: float) -> None:
        with self._lock:
            next_volume = self.volume + delta
        self.set_volume(next_volume)


def clamp_volume(volume: float) -> float:
    return max(MIN_VOLUME, min(MAX_VOLUME, round(volume, 2)))


def volume_label(volume: float) -> str:
    return f"{int(round(volume * 100))}%"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Play the bundled/default sound whenever Enter is pressed in a terminal "
            "or known editor terminal host. Sound and volume can be changed from the tray."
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
        "--no-tray",
        action="store_true",
        help="run without the tray/menu-bar icon",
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


def load_tray_modules():
    try:
        import pystray  # type: ignore
        from PIL import Image, ImageDraw  # type: ignore
    except ImportError as exc:
        raise FunnyTerminalError(
            "Missing tray dependencies. Install them with:\n"
            "  .venv/bin/pip install -r requirements.txt"
        ) from exc
    return pystray, Image, ImageDraw


def ensure_ready(show_tray: bool = True) -> None:
    state = AppState()
    sound_path, volume = state.snapshot()

    if not sound_path.exists():
        raise FunnyTerminalError(f"Default sound file does not exist: {DEFAULT_SOUND_PATH}")

    load_keyboard_module()

    if show_tray:
        load_tray_modules()

    if not find_audio_command(sound_path, volume):
        system = platform.system().lower()
        if system == "linux":
            raise FunnyTerminalError(
                "No supported Linux MP3 player found. Install one of: mpv, ffplay, mpg123, cvlc."
            )
        raise FunnyTerminalError("No supported audio player found for this platform.")


def find_audio_command(sound_path: Path, volume: float) -> list[str] | None:
    system = platform.system().lower()
    clamped_volume = clamp_volume(volume)

    if system == "darwin" and shutil.which("afplay"):
        return ["afplay", "-v", f"{clamped_volume:.2f}", str(sound_path)]

    if system == "windows" and shutil.which("powershell"):
        uri = sound_path.as_uri()
        script = (
            "Add-Type -AssemblyName presentationCore; "
            "$player = New-Object System.Windows.Media.MediaPlayer; "
            f"$player.Open([uri]'{uri}'); "
            f"$player.Volume = {clamped_volume:.2f}; "
            "for ($i = 0; $i -lt 50 -and -not $player.NaturalDuration.HasTimeSpan; $i++) { "
            "Start-Sleep -Milliseconds 100 }; "
            "$player.Play(); "
            "$duration = 2600; "
            "if ($player.NaturalDuration.HasTimeSpan) { "
            "$duration = [int]$player.NaturalDuration.TimeSpan.TotalMilliseconds + 250 }; "
            "Start-Sleep -Milliseconds $duration"
        )
        return ["powershell", "-NoProfile", "-Command", script]

    percent_volume = str(int(round(clamped_volume * 100)))
    mpg123_scale = str(int(round(clamped_volume * 32768)))
    candidates = [
        (
            "mpv",
            ["mpv", "--no-video", "--really-quiet", f"--volume={percent_volume}", str(sound_path)],
        ),
        (
            "ffplay",
            [
                "ffplay",
                "-nodisp",
                "-autoexit",
                "-loglevel",
                "quiet",
                "-volume",
                percent_volume,
                str(sound_path),
            ],
        ),
        ("mpg123", ["mpg123", "-q", "-f", mpg123_scale, str(sound_path)]),
        (
            "cvlc",
            [
                "cvlc",
                "--play-and-exit",
                "--intf",
                "dummy",
                f"--gain={clamped_volume:.2f}",
                str(sound_path),
            ],
        ),
    ]
    for binary, command in candidates:
        if shutil.which(binary):
            return command

    return None


def play_sound(state: AppState, verbose: bool) -> None:
    sound_path, volume = state.snapshot()
    command = find_audio_command(sound_path, volume)
    if not command:
        raise FunnyTerminalError("No supported audio player found.")

    if verbose:
        print(f"Playing {sound_path} at {volume_label(volume)}", flush=True)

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


def create_tray_image(Image, ImageDraw):
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    draw.rounded_rectangle((10, 18, 34, 46), radius=4, fill=(45, 45, 45, 255))
    draw.polygon([(34, 24), (50, 14), (50, 50), (34, 40)], fill=(45, 45, 45, 255))
    draw.arc((42, 20, 62, 44), start=-45, end=45, fill=(45, 45, 45, 255), width=4)
    draw.arc((36, 12, 70, 52), start=-45, end=45, fill=(45, 45, 45, 255), width=4)

    return image


def short_path_label(path: Path) -> str:
    name = path.name or str(path)
    if len(name) <= 34:
        return name
    return f"{name[:15]}...{name[-16:]}"


def choose_sound_file() -> Path | None:
    system = platform.system().lower()
    if system == "darwin" and shutil.which("osascript"):
        command = [
            "osascript",
            "-e",
            (
                'set chosenFile to choose file with prompt "Choose a sound file" '
                'of type {"mp3", "m4a", "wav", "aac", "flac"}'
            ),
            "-e",
            "POSIX path of chosenFile",
        ]
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        path = result.stdout.strip()
        return Path(path).expanduser() if result.returncode == 0 and path else None

    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError:
        return None

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        path = filedialog.askopenfilename(
            title="Choose a sound file",
            filetypes=[
                ("Audio files", "*.mp3 *.m4a *.wav *.aac *.flac"),
                ("All files", "*.*"),
            ],
        )
    finally:
        root.destroy()

    return Path(path).expanduser() if path else None


def update_tray_title(icon, state: AppState) -> None:
    sound_path, volume = state.snapshot()
    icon.title = f"Funny Terminal: {short_path_label(sound_path)} at {volume_label(volume)}"
    icon.update_menu()


def run_tray_icon(state: AppState, stop_event: threading.Event, verbose: bool) -> None:
    pystray, Image, ImageDraw = load_tray_modules()

    def current_sound_text(item) -> str:
        sound_path, _ = state.snapshot()
        return f"Sound: {short_path_label(sound_path)}"

    def current_volume_text(item) -> str:
        _, volume = state.snapshot()
        return f"Volume: {volume_label(volume)}"

    def change_sound(icon, item) -> None:
        sound_path = choose_sound_file()
        if not sound_path:
            return

        try:
            state.set_sound(sound_path)
        except FunnyTerminalError as exc:
            print(exc, file=sys.stderr, flush=True)
            return

        update_tray_title(icon, state)
        if verbose:
            print(f"Sound changed to {sound_path}", flush=True)

    def reset_sound(icon, item) -> None:
        state.reset_sound()
        update_tray_title(icon, state)
        if verbose:
            print(f"Sound reset to {DEFAULT_SOUND_PATH}", flush=True)

    def set_volume(volume: float):
        def action(icon, item) -> None:
            state.set_volume(volume)
            update_tray_title(icon, state)
            if verbose:
                print(f"Volume set to {volume_label(volume)}", flush=True)

        return action

    def volume_down(icon, item) -> None:
        state.adjust_volume(-VOLUME_STEP)
        update_tray_title(icon, state)

    def volume_up(icon, item) -> None:
        state.adjust_volume(VOLUME_STEP)
        update_tray_title(icon, state)

    def is_volume(volume: float):
        def checked(item) -> bool:
            _, current_volume = state.snapshot()
            return abs(current_volume - volume) < 0.01

        return checked

    def test_sound(icon, item) -> None:
        play_sound(state, verbose)

    def quit_app(icon, item) -> None:
        stop_event.set()
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem(current_sound_text, None, enabled=False),
        pystray.MenuItem("Change Sound...", change_sound),
        pystray.MenuItem("Reset to Bundled Sound", reset_sound),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(current_volume_text, None, enabled=False),
        pystray.MenuItem("Volume Down", volume_down),
        pystray.MenuItem("Volume Up", volume_up),
        pystray.MenuItem(
            "Set Volume",
            pystray.Menu(
                pystray.MenuItem("Muted", set_volume(0.0), checked=is_volume(0.0), radio=True),
                pystray.MenuItem("25%", set_volume(0.25), checked=is_volume(0.25), radio=True),
                pystray.MenuItem("50%", set_volume(0.5), checked=is_volume(0.5), radio=True),
                pystray.MenuItem("75%", set_volume(0.75), checked=is_volume(0.75), radio=True),
                pystray.MenuItem("100%", set_volume(1.0), checked=is_volume(1.0), radio=True),
            ),
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Test Sound", test_sound),
        pystray.MenuItem("Quit Funny Terminal", quit_app),
    )

    icon = pystray.Icon("funny-terminal", create_tray_image(Image, ImageDraw), menu=menu)
    update_tray_title(icon, state)

    def stop_icon_when_requested() -> None:
        stop_event.wait()
        icon.stop()

    threading.Thread(target=stop_icon_when_requested, daemon=True).start()
    icon.run()


def run_listener(args: argparse.Namespace) -> None:
    ensure_ready(show_tray=not args.no_tray)
    state = AppState()
    keyboard = load_keyboard_module()
    stop_event = threading.Event()
    last_play = 0.0
    debounce_seconds = max(args.debounce_ms, 0) / 1000.0

    write_pid_file()
    install_signal_handlers(stop_event)

    sound_path, volume = state.snapshot()
    print(
        f"funny-terminal is running with sound: {sound_path} at {volume_label(volume)}",
        flush=True,
    )
    if not args.no_tray:
        print("Tray/menu-bar icon is enabled.", flush=True)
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
        play_sound(state, args.verbose)

    listener = keyboard.Listener(on_press=on_press)
    listener.start()

    try:
        if args.no_tray:
            while not stop_event.wait(0.5):
                pass
        else:
            run_tray_icon(state, stop_event, args.verbose)
    finally:
        stop_event.set()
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
            ensure_ready(show_tray=not args.no_tray)
            start_daemon()
            return 0

        run_listener(args)
        return 0
    except FunnyTerminalError as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

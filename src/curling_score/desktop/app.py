"""Start the desktop app: ``python -m curling_score.desktop``.

On Windows the Start-menu shortcut runs this under ``pythonw.exe`` from the
installed folder, which looks like::

    CurlingScore\\
        app.json            version, written by the build
        python\\             embeddable Python with every package installed
        ffmpeg\\ffmpeg.exe
        deno\\deno.exe       yt-dlp's JavaScript runtime for YouTube's challenge
        weights\\*.onnx      the models, exported (scripts/export_onnx.py)

Everything the app writes goes under ``%LOCALAPPDATA%\\CurlingScore`` (or
``$CURLING_SCORE_APP_DATA``): ``runs\\`` (one folder per video), ``cache\\``
(downloads, proxies, detections), ``logs\\`` and ``settings.json``.

It opens the home page in the default browser and sits in the notification
area (pystray) with Open and Quit. Launching it again while it runs only opens
the page again.
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import secrets
import shutil
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

log = logging.getLogger("curling_score.desktop")

APP_NAME = "CurlingScore"
DATA_ENV_VAR = "CURLING_SCORE_APP_DATA"
RELEASES_API = "https://api.github.com/repos/wdimmit/curling_stats/releases?per_page=30"
# The app's releases are tagged app-v<version>; the repo may carry other releases.
TAG_PREFIX = "app-v"
YTDLP_CHECK_EVERY_S = 24 * 3600


def data_root() -> Path:
    chosen = os.environ.get(DATA_ENV_VAR)
    if chosen:
        return Path(chosen)
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP_NAME
    return Path.home() / ".local" / "share" / "curling-score-app"


def install_root() -> Path | None:
    """The installed app's folder (the one holding ``app.json``), or None when
    running from a development checkout."""
    exe = Path(sys.executable).resolve()
    for base in (exe.parent.parent, exe.parent):
        if (base / "app.json").is_file():
            return base
    return None


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def configure_environment(install: Path | None, data: Path) -> dict:
    """Point the pipeline at the bundled tools, models and the app's cache.
    Returns ``app.json`` (``{}`` in a checkout)."""
    info = {}
    if install is not None:
        info = _read_json(install / "app.json", {})
        extra = [install / "ffmpeg", install / "ffmpeg" / "bin", install / "deno"]
        os.environ["PATH"] = os.pathsep.join(
            [str(p) for p in extra if p.is_dir()] + [os.environ.get("PATH", "")])
        weights = install / "weights"
        if weights.is_dir():
            os.environ.setdefault("CURLING_SCORE_WEIGHTS_DIR", str(weights))
    os.environ.setdefault("CURLING_SCORE_CACHE", str(data / "cache"))
    # Before ultralytics is imported, which reads it once: the app's Python is
    # never changed behind its back (`ortbackend.no_autoinstall`).
    os.environ["YOLO_AUTOINSTALL"] = "false"
    return info


def configure_logging(data: Path) -> Path:
    logs = data / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    path = logs / "app.log"
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=5 * 1024**2,
                                                   backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.WARNING)
    logging.getLogger("curling_score").setLevel(logging.INFO)
    # pythonw has no console: stdout and stderr are None, and anything that
    # writes to them (a library's progress bar, a stray print) would raise.
    if sys.stdout is None or sys.stderr is None:
        stream = open(logs / "console.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        sys.stdout = sys.stdout or stream
        sys.stderr = sys.stderr or stream
    _record_crashes(logs)
    return path


_crash_file = None


def _record_crashes(logs: Path) -> None:
    """A native crash (a GPU driver, onnxruntime) kills the app without a
    Python traceback, leaving app.log to stop mid-run with no word why.
    `faulthandler` writes every thread's stack to crash.log as it dies."""
    import faulthandler

    global _crash_file
    if _crash_file is not None:
        return
    _crash_file = open(logs / CRASH_LOG, "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    _crash_file.write(f"--- started {time.strftime('%Y-%m-%d %H:%M:%S')} pid {os.getpid()}\n")
    faulthandler.enable(file=_crash_file, all_threads=True)


CRASH_LOG = "crash.log"

# How often a running app writes its own and the PC's memory to the log.
HEARTBEAT_S = 60.0


def resource_note(last: dict | None = None) -> str:
    """The app's and the PC's memory and CPU, for the log: what tells a run
    that is paging from one that is working. ``last`` carries the page-fault
    count from one call to the next."""
    try:
        import psutil
    except ImportError:
        return "memory unknown"
    gb = 1024**3
    mem = psutil.Process().memory_info()
    vm = psutil.virtual_memory()
    app = f"app {mem.rss / gb:.1f} GB"
    peak = getattr(mem, "peak_wset", None)          # Windows only
    if peak:
        app += f" (peak {peak / gb:.1f})"
    parts = [app, f"PC free {vm.available / gb:.1f} of {vm.total / gb:.1f} GB"]
    try:
        parts.append(f"swap used {psutil.swap_memory().used / gb:.1f} GB")
    except (OSError, RuntimeError):
        pass
    faults = getattr(mem, "num_page_faults", None)  # Windows only
    if faults is not None and last is not None:
        if "faults" in last:
            parts.append(f"page faults +{faults - last['faults']}")
        last["faults"] = faults
    parts.append(f"CPU {psutil.cpu_percent(None):.0f}%")
    return ", ".join(parts)


def heartbeat(app: "App", stopped: threading.Event, every: float = HEARTBEAT_S) -> None:
    """While a run is going, log where it is and the memory every ``every``
    seconds: an end runs many minutes between its own log lines."""
    from curling_score.detect import ortbackend

    last: dict = {}
    while not stopped.wait(every):
        running = [r for r in app.runs.list() if r["state"] == "running"]
        if running:
            r = running[0]
            log.info("run %s: %s %.0f%% (%s); %s", r["id"], r["phase"],
                     100 * (r.get("fraction") or 0.0), r.get("message") or "",
                     resource_note(last))
            log.info("  at %s", where())
            models = ortbackend.stats()
            if models:
                log.info("  models: %s", models)


def where(thread: str = "runs", depth: int = 5) -> str:
    """The innermost of our and our libraries' frames ``thread`` is in now:
    an end's stages run many minutes between their own log lines."""
    import traceback

    ident = next((t.ident for t in threading.enumerate() if t.name == thread), None)
    frame = sys._current_frames().get(ident) if ident is not None else None
    if frame is None:
        return "(not running)"
    roots = tuple(str(Path(m.__file__).parent) for m in
                  (sys.modules.get(n) for n in ("curling_score", "ultralytics", "onnxruntime"))
                  if m is not None and getattr(m, "__file__", None))
    keep = [f for f in traceback.extract_stack(frame) if f.filename.startswith(roots)]
    return (" < ".join(f"{Path(f.filename).stem}.{f.name}:{f.lineno}" for f in reversed(keep[-depth:]))
            or "(outside the app's code)")


def already_running(data: Path) -> int | None:
    """The port of an instance already serving, or None."""
    port = _read_json(data / "port.json", {}).get("port")
    if not port:
        return None
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/app/api/ping", timeout=2) as r:
            if json.loads(r.read()).get("app") == "curling-score":
                return int(port)
    except (OSError, ValueError):
        pass
    return None


def _version_key(text: str) -> tuple:
    return tuple(int(p) if p.isdigit() else -1 for p in str(text).lstrip("v").split("."))


def newer(tag: str, current: str) -> bool:
    """Whether release ``tag`` (``2026.12.7``) is later than ``current``."""
    if not tag or current == "dev":
        return False
    return _version_key(tag) > _version_key(current)


# What a game needs: the CPU path peaked at ~13 GB on 2026-12-07 (hOKZ, ONNX),
# and Windows and a browser need the rest. Agreed with the user the same day.
NEED_RAM_BYTES = 16 * 1024**3
# Windows reports a "16 GB" PC as a little under 16 GiB once the GPU and
# firmware have taken theirs.
RAM_SLACK = 0.9


def ram_bytes() -> int | None:
    """The PC's physical memory, or None where it cannot be read."""
    if sys.platform == "win32":
        import ctypes

        class MemoryStatusEx(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        status = MemoryStatusEx()
        status.dwLength = ctypes.sizeof(MemoryStatusEx)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
        return int(status.ullTotalPhys)
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return None


def low_ram(total: int | None) -> bool:
    return total is not None and total < NEED_RAM_BYTES * RAM_SLACK


def folder_bytes(path: Path) -> int:
    total = 0
    for p in path.rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return total


class App:
    """What the server asks for: the runs, the settings, the machine."""

    def __init__(self, data: Path, *, install: Path | None = None, info: dict | None = None,
                 runs=None, device: str | None = None, ram: int | None = -1):
        from curling_score.desktop.runs import RunManager

        self.data = data
        self.install = install
        self.info = info or {}
        self.version = self.info.get("version", "dev")
        self.token = secrets.token_urlsafe(24)
        self.settings_path = data / "settings.json"
        self.settings = _read_json(self.settings_path, {})
        self._apply_settings()
        self.device = device
        self.ram = ram_bytes() if ram == -1 else ram
        self.cache_root = Path(os.environ.get("CURLING_SCORE_CACHE") or data / "cache")
        self.runs = runs or RunManager(data / "runs", cache_root=self.cache_root, device=device)
        self.update = {"app": None, "ytdlp": None}
        self.on_quit = None

    # -- settings -------------------------------------------------------------

    def _apply_settings(self) -> None:
        cookies = self.settings.get("cookies")
        if cookies:
            os.environ["YTDLP_COOKIES"] = cookies
        else:
            os.environ.pop("YTDLP_COOKIES", None)

    def update_settings(self, body: dict) -> dict:
        if "cookies" in body:
            cookies = str(body.get("cookies") or "").strip().strip('"')
            if cookies and not Path(cookies).is_file():
                raise ValueError(f"no file at {cookies}")
            self.settings["cookies"] = cookies or None
        from curling_score.desktop.runs import write_json

        self.data.mkdir(parents=True, exist_ok=True)
        write_json(self.settings_path, self.settings)
        self._apply_settings()
        return self.settings

    # -- what the page shows --------------------------------------------------

    def state(self) -> dict:
        from curling_score.desktop.runs import club_choices

        return {
            "version": self.version,
            "device": self.device,
            "runs": self.runs.list(),
            "clubs": club_choices(),
            "settings": self.settings,
            "cache_bytes": folder_bytes(self.cache_root) if self.cache_root.is_dir() else 0,
            "update": self.update,
            "ram_bytes": self.ram,
            "low_ram": low_ram(self.ram),
        }

    def diagnostics(self) -> str:
        import platform

        lines = [f"Curling Score {self.version}", f"Python {sys.version.split()[0]}",
                 f"{platform.platform()}", f"Models run on: {self.device}",
                 f"Memory: {self.ram / 1024**3:.1f} GB" if self.ram else "Memory: unknown",
                 f"Data folder: {self.data}", ""]
        try:
            import onnxruntime
            lines.append(f"ONNX Runtime {onnxruntime.__version__}: "
                         f"{', '.join(onnxruntime.get_available_providers())}")
        except ImportError as exc:
            lines.append(f"ONNX Runtime will not import: {exc}")
        try:
            import yt_dlp.version
            lines.append(f"yt-dlp {yt_dlp.version.__version__}")
        except ImportError:
            pass
        lines.append(f"ffmpeg: {shutil.which('ffmpeg')}  deno: {shutil.which('deno')}")
        lines.append("")
        for run in self.runs.list()[:10]:
            lines.append(f"{run['id']} {run['state']} {run['phase']} "
                         f"{100 * (run.get('fraction') or 0.0):.0f}% {run.get('message') or ''} "
                         f"{run.get('detail') or run.get('error') or ''}")
        lines.append(f"Now: {resource_note()}")
        logs = self.data / "logs"
        crash = logs / CRASH_LOG
        if crash.is_file():
            dumps = [ln for ln in crash.read_text(encoding="utf-8", errors="replace").splitlines()
                     if not ln.startswith("--- started")]
            if dumps:
                lines += ["", "--- crash.log (last 80 lines) ---", *dumps[-80:]]
        log_path = logs / "app.log"
        if log_path.is_file():
            tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
            lines += ["", "--- app.log (last 200 lines) ---", *tail]
        return "\n".join(lines)

    def free_space(self) -> int:
        """Delete downloaded videos and their proxies, except the running one's.
        Detections stay: they are small, and a re-run reads from them."""
        busy = {r["id"] for r in self.runs.list() if r["state"] in ("queued", "running")}
        freed = 0
        for sub in ("videos", "proxies"):
            for path in (self.cache_root / sub).glob("*"):
                if path.name[:11] in busy or not path.is_file():
                    continue
                try:
                    size = path.stat().st_size
                    path.unlink()
                    freed += size
                except OSError:
                    log.warning("could not delete %s", path)
        log.info("free space: deleted %.1f GB of videos and proxies", freed / 1024**3)
        return freed

    def quit_soon(self) -> None:
        if self.on_quit is not None:
            threading.Timer(0.3, self.on_quit).start()

    # -- updates --------------------------------------------------------------

    def check_app_update(self) -> None:
        if self.version == "dev":
            return
        try:
            req = urllib.request.Request(RELEASES_API, headers={"User-Agent": "curling-score-app"})
            with urllib.request.urlopen(req, timeout=10) as r:
                releases = json.loads(r.read())
        except (OSError, ValueError):
            return
        for release in releases if isinstance(releases, list) else []:
            tag = str(release.get("tag_name") or "")
            if release.get("draft") or release.get("prerelease") or not tag.startswith(TAG_PREFIX):
                continue
            version = tag[len(TAG_PREFIX):]
            if newer(version, self.version):
                self.update["app"] = {"version": version, "url": release.get("html_url")}
            return

    def update_ytdlp(self) -> None:
        """Keep the YouTube downloader current: YouTube changes, and a yt-dlp a
        few weeks old stops working. At most once a day, into the app's own
        Python, before any run imports it."""
        if self.install is None:
            return
        stamp = self.data / "ytdlp-checked"
        try:
            if time.time() - stamp.stat().st_mtime < YTDLP_CHECK_EVERY_S:
                return
        except OSError:
            pass
        import subprocess

        from curling_score import oscompat

        python = Path(sys.executable)
        if python.name.lower() == "pythonw.exe":
            python = python.with_name("python.exe")
        try:
            done = subprocess.run(
                [str(python), "-m", "pip", "install", "--upgrade", "--disable-pip-version-check",
                 "--no-warn-script-location", "yt-dlp", "yt-dlp-ejs"],
                capture_output=True, text=True, timeout=300, **oscompat.NO_WINDOW)
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("yt-dlp update failed: %s", exc)
            return
        if done.returncode == 0:
            stamp.parent.mkdir(parents=True, exist_ok=True)
            stamp.touch()
            self.update["ytdlp"] = "checked"
        else:
            log.warning("yt-dlp update failed: %s", done.stderr[-2000:])


def _device_name() -> str:
    from curling_score.detect import ortbackend
    from curling_score import weights as weights_mod

    try:
        onnx = ortbackend.is_onnx(weights_mod.default_path())
    except (FileNotFoundError, weights_mod.NoModelError):
        return "no models found"
    if onnx:
        return ortbackend.device_name()
    import torch

    return "CUDA (GPU)" if torch.cuda.is_available() else "CPU"


def _tray(app: App, url: str, stop) -> bool:
    """Run the notification-area icon until Quit. False when pystray isn't there."""
    try:
        import pystray
        from PIL import Image, ImageDraw
    except ImportError:
        return False
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((4, 4, 60, 60), fill=(200, 30, 40, 255))
    draw.ellipse((18, 18, 46, 46), fill=(245, 200, 30, 255))
    icon = pystray.Icon(
        "curling-score", image, "Curling Score",
        menu=pystray.Menu(
            pystray.MenuItem("Open", lambda: webbrowser.open(url), default=True),
            pystray.MenuItem("Quit", lambda: icon.stop()),
        ))
    app.on_quit = icon.stop
    icon.run()
    stop()
    return True


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="curling-score-app")
    parser.add_argument("--no-browser", action="store_true", help="don't open the home page")
    parser.add_argument("--no-tray", action="store_true", help="no notification-area icon")
    args = parser.parse_args(argv)
    data = data_root()
    data.mkdir(parents=True, exist_ok=True)
    port = already_running(data)
    if port is not None:
        if not args.no_browser:
            webbrowser.open(f"http://127.0.0.1:{port}/")
        return 0

    install = install_root()
    info = configure_environment(install, data)
    configure_logging(data)
    log.info("starting %s from %s, data in %s", info.get("version", "dev"),
             install or "a checkout", data)

    from curling_score.desktop.server import make_server

    app = App(data, install=install, info=info, device=_device_name())
    server = make_server(app)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/"
    from curling_score.desktop.runs import write_json

    write_json(data / "port.json", {"port": port, "pid": os.getpid()})
    threading.Thread(target=server.serve_forever, name="http", daemon=True).start()

    def background():
        app.update_ytdlp()          # before the first run imports yt-dlp
        app.runs.start()
        app.check_app_update()

    threading.Thread(target=background, name="startup", daemon=True).start()
    if not args.no_browser:
        webbrowser.open(url)

    stopped = threading.Event()
    threading.Thread(target=heartbeat, args=(app, stopped), name="heartbeat",
                     daemon=True).start()

    def stop():
        log.info("quitting")
        app.runs.stop(timeout=10)
        server.shutdown()
        (data / "port.json").unlink(missing_ok=True)
        stopped.set()

    if args.no_tray or not _tray(app, url, stop):
        app.on_quit = stop
        print(f"Curling Score at {url}   (ctrl-c to stop)")
        try:
            stopped.wait()
        except KeyboardInterrupt:
            stop()
    return 0

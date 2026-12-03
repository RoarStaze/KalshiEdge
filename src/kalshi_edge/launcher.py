from __future__ import annotations

"""One-terminal supervisor for the read-only KalshiEdge local application."""

import argparse
import json
import logging
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from typing import IO

from .bootstrap.config import BootstrapSettings
from .bootstrap.live import load_default_bundle
from .bootstrap.runtime_identity import dashboard_build_id

LOG = logging.getLogger(__name__)
DASHBOARD_PORT = 8899
HEALTH_ENDPOINT = "/api/health"
STARTUP_TIMEOUT_SECONDS = 25


def _dashboard_healthy(port: int) -> bool:
    """Accept only our own dashboard; an unrelated service must not be reused."""
    try:
        request = urllib.request.Request(f"http://127.0.0.1:{port}{HEALTH_ENDPOINT}")
        with urllib.request.urlopen(request, timeout=0.5) as response:
            if response.status != 200:
                return False
            data = json.load(response)
        return data.get("app") == "kalshiedge" and data.get("service") == "unified-dashboard"
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, TypeError):
        return False


def _dashboard_running_build(port: int) -> str | None:
    """Read the build frozen in the *running* server, not its updated files."""
    try:
        request = urllib.request.Request(f"http://127.0.0.1:{port}{HEALTH_ENDPOINT}")
        with urllib.request.urlopen(request, timeout=0.5) as response:
            if response.status != 200:
                return None
            data = json.load(response)
        if (data.get("app") != "kalshiedge"
                or data.get("service") != "unified-dashboard"):
            return None
        build = data.get("dashboard_build_id")
        return build if isinstance(build, str) and build else None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, TypeError):
        return None


def _tcp_busy(port: int) -> bool:
    import socket

    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def _tail_log(path: Path, limit: int = 14) -> str:
    try:
        with path.open("rb") as stream:
            stream.seek(0, 2)
            size = stream.tell()
            stream.seek(max(0, size - 12000))
            text = stream.read().decode("utf-8", errors="replace")
        return "\n".join(text.splitlines()[-limit:])
    except OSError:
        return "(log not accessible)"


def _spawn_service(args: list[str], root: Path, log: IO[bytes]) -> subprocess.Popen:
    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    return subprocess.Popen(
        [sys.executable, "-m", "kalshi_edge.cli", *args],
        cwd=str(root),
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        creationflags=creationflags,
        start_new_session=os.name != "nt",
    )


def _request_training_shutdown(data_root: Path, *, timeout_seconds: float = 1.0) -> bool:
    """Allow the training worker to checkpoint before Windows kills child tree.

    Unexpected window/terminal termination cannot run this hook. Persistent
    current.json and signed dataset rows still permit restart recovery.
    """
    try:
        from .bootstrap import training_cycle, training_pause
        run = training_cycle._run_state(data_root)
        if not run:
            return False
        if run.get("stage") == "PAUSED" and run.get("suspended_in_memory") is True:
            pid, token = run.get("worker_pid"), run.get("worker_identity")
            from .bootstrap import training_process_control
            return (type(pid) is int and isinstance(token, str)
                    and training_process_control.is_alive(pid, token))
        if run.get("stage") not in training_cycle.ACTIVE_WORKER_STAGES:
            return False
        run_id = run.get("run_id")
        if not isinstance(run_id, str):
            return False
        intent = training_pause.read_pause(data_root)
        manual = bool(intent.get("run_id") == run_id
                      and intent.get("pause_requested") and intent.get("manual"))
        if run.get("stage") in ("TRAINING", "FITTING"):
            if training_cycle._suspend_training_fit(data_root, run, manual=manual):
                return True  # Leave only the verified suspended worker alive.
        if manual:
            return False  # Never silently change explicit manual pause intent.
        training_pause.set_pause(data_root, run_id=run_id, manual=False)
        deadline = time.monotonic() + max(0.0, timeout_seconds)
        while time.monotonic() < deadline:
            run = training_cycle._run_state(data_root)
            if run is None or run.get("stage") in ("PAUSED", "COMPLETE", "FAILED"):
                return False
            time.sleep(0.05)
    except Exception:
        LOG.exception("Could not request graceful training checkpoint at shutdown")
    return False


def _stop(service: subprocess.Popen | None, *, preserve_children: bool = False) -> None:
    if service is None or service.poll() is not None:
        return
    # The dashboard can own a long-running Train Now child process. Stopping
    # only the HTTP server process on Windows leaves that child orphaned.
    # Stop the entire process tree, and never touch unrelated process IDs.
    if os.name == "nt":
        try:
            result = subprocess.run(
                (["taskkill", "/PID", str(service.pid), "/F"]
                 if preserve_children else
                 ["taskkill", "/PID", str(service.pid), "/T", "/F"]),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                check=False, timeout=15,
            )
            if result.returncode == 0:
                service.wait(timeout=5)
                return
        except (OSError, subprocess.SubprocessError):
            pass
    elif not preserve_children:
        import signal
        try:
            os.killpg(service.pid, signal.SIGTERM)
            service.wait(timeout=8)
            return
        except (ProcessLookupError, PermissionError, subprocess.TimeoutExpired):
            pass
    service.terminate()
    try:
        service.wait(timeout=8)
    except subprocess.TimeoutExpired:
        service.kill()
        service.wait(timeout=5)


class SingleStarter:
    """Best-effort portable, process-held lock against duplicate one-command launches."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.file: IO[bytes] | None = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.file = self.path.open("a+b")
        self.file.seek(0)
        self.file.write(b"0")
        self.file.flush()
        self.file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError) as exc:
            self.file.close()
            self.file = None
            raise RuntimeError("KalshiEdge is already running through 'kalshiedge start'.") from exc
        return self

    def __exit__(self, *_exc):
        if self.file is not None:
            self.file.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
            self.file.close()
            self.file = None


def start(*, port: int = DASHBOARD_PORT, open_browser: bool = True) -> int:
    settings = BootstrapSettings()
    root = Path.cwd().resolve()
    data_root = settings.bootstrap_dir.resolve()
    log_dir = data_root / "diagnostics"
    log_dir.mkdir(parents=True, exist_ok=True)

    try:
        bundle = load_default_bundle(data_root)
    except Exception as exc:
        print(f"Cannot start KalshiEdge: promoted model verification failed: {exc}", file=sys.stderr)
        return 2

    print("=== KALSHIEDGE LOCAL APPLICATION ===", flush=True)
    print(f"Model: {bundle.model_version}  {bundle.bundle_sha256}", flush=True)
    print("Read-only: no automatic order placement.", flush=True)

    existing_dashboard = _dashboard_healthy(port)
    if existing_dashboard:
        # A git pull changes on-disk Python/HTML, but does not reload a
        # previously started dashboard's imported modules and cached pages.
        # Refuse to silently serve the obsolete paper 480s-final gate.
        try:
            expected_build = dashboard_build_id()
        except OSError as exc:
            print(f"Could not verify local dashboard sources: {exc}", file=sys.stderr)
            return 2
        running_build = _dashboard_running_build(port)
        if running_build != expected_build:
            print(
                f"Outdated KalshiEdge dashboard is still running on port {port}.",
                file=sys.stderr,
            )
            print(
                f"Running dashboard build: {running_build or 'unknown/old'}; "
                f"updated local build: {expected_build}.",
                file=sys.stderr,
            )
            print(
                "Refusing to reuse outdated Python modules. Return to the "
                "terminal that started the old dashboard and press Ctrl+C "
                "to stop it safely. If training is active, allow it to "
                "checkpoint before restarting. Do not kill unrelated Python "
                "processes.",
                file=sys.stderr,
            )
            print(
                "Then run: python -m kalshi_edge.cli start", file=sys.stderr,
            )
            return 2
    if not existing_dashboard and _tcp_busy(port):
        print(f"Port {port} is occupied by a different service. Stop it or select --port.", file=sys.stderr)
        return 2

    dashboard_url = f"http://127.0.0.1:{port}/workspace"
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    history_log = log_dir / f"app-history-{timestamp}.log"
    predictor_log = log_dir / f"app-predictor-{timestamp}.log"
    weather_log = log_dir / f"app-weather-{timestamp}.log"
    history: subprocess.Popen | None = None
    predictor: subprocess.Popen | None = None
    weather: subprocess.Popen | None = None

    try:
        with SingleStarter(log_dir / "app-start.lock"), ExitStack() as logs:
            if not existing_dashboard:
                history = _spawn_service(
                    ["final-history", "--port", str(port)],
                    root,
                    logs.enter_context(history_log.open("ab")),
                )
                deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
                while time.monotonic() < deadline:
                    if _dashboard_healthy(port):
                        break
                    if history.poll() is not None:
                        break
                    time.sleep(0.25)
                if not _dashboard_healthy(port):
                    print("History dashboard did not start. Log:", history_log, file=sys.stderr)
                    print(_tail_log(history_log), file=sys.stderr)
                    return 2
                print(f"History server PID: {history.pid}", flush=True)
            else:
                print(f"Reusing existing KalshiEdge history server on port {port}.", flush=True)

            predictor = _spawn_service(
                ["predict-live"],
                root,
                logs.enter_context(predictor_log.open("ab")),
            )
            # Give immediate configuration failures a chance to surface before
            # opening the dashboard. Delayed feed discovery is normal.
            time.sleep(0.8)
            if predictor.poll() is not None:
                print(f"Predictor exited with status {predictor.returncode}. Log: {predictor_log}", file=sys.stderr)
                print(_tail_log(predictor_log), file=sys.stderr)
                return 2

            # Keep weather independent of BTC model and market trading.
            # One child manages both NOAA collectors and is stopped when
            # this launcher exits. A weather-only failure must not stop BTC.
            try:
                weather = _spawn_service(
                    ["weather-watch"], root,
                    logs.enter_context(weather_log.open("ab")),
                )
            except (OSError, RuntimeError) as exc:
                print(f"Weather collector could not start: {exc}. "
                      f"See {weather_log}", file=sys.stderr)
            else:
                time.sleep(0.25)
                if weather.poll() is not None:
                    print(f"Weather collector exited (status {weather.returncode}). "
                          f"See {weather_log}", file=sys.stderr)
                    print(_tail_log(weather_log), file=sys.stderr)
                    weather = None
                else:
                    print(f"Weather collector PID: {weather.pid} "
                          "(automatic METAR + HRRR/NBM)", flush=True)

            print(f"Live predictor PID: {predictor.pid}", flush=True)
            print("Dashboard:", dashboard_url, flush=True)
            print("Weather log:", weather_log, flush=True)
            print("Predictor log:", predictor_log, flush=True)
            print("Settlement/history log:", history_log if history is not None else "(existing server)", flush=True)
            print("Keep this terminal open. Press Ctrl+C to stop.", flush=True)

            if open_browser:
                try:
                    opened = webbrowser.open_new_tab(dashboard_url)
                    if not opened:
                        print("Browser did not open automatically. Open the dashboard URL above.", flush=True)
                except (OSError, webbrowser.Error) as exc:
                    print(f"Browser could not open automatically: {exc}", flush=True)

            while True:
                if weather is not None and weather.poll() is not None:
                    print(f"Weather collector stopped (exit {weather.returncode}). "
                          f"See {weather_log}", file=sys.stderr)
                    print(_tail_log(weather_log), file=sys.stderr)
                    weather = None
                if predictor.poll() is not None:
                    print(f"Live predictor stopped (exit {predictor.returncode}). Log: {predictor_log}", file=sys.stderr)
                    print(_tail_log(predictor_log), file=sys.stderr)
                    return 2
                if history is not None and history.poll() is not None:
                    print(f"History service stopped (exit {history.returncode}). Log: {history_log}", file=sys.stderr)
                    print(_tail_log(history_log), file=sys.stderr)
                    return 2
                if history is None and not _dashboard_healthy(port):
                    print("Previously running history server is no longer available.", file=sys.stderr)
                    return 2
                time.sleep(1.0)
    except KeyboardInterrupt:
        print("\nStopping KalshiEdge services...", flush=True)
        return 0
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    finally:
        # When this launcher owns the history service, request a durable
        # checkpoint before the Windows /T /F process-tree fallback.
        # If the dashboard was reused, it belongs to another launcher.
        preserve_training_worker = bool(
            _request_training_shutdown(data_root)
        ) if history is not None else False
        _stop(weather)
        _stop(predictor)
        _stop(history, preserve_children=preserve_training_worker)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kalshiedge", description="KalshiEdge local application launcher")
    sub = parser.add_subparsers(dest="command", required=True)
    command = sub.add_parser("start", help="start predictor, settlement tracking and unified local dashboard")
    command.add_argument("--no-browser", action="store_true", help="do not open the dashboard browser tab")
    command.add_argument("--port", type=int, default=DASHBOARD_PORT, help="dashboard TCP port (default 8899)")
    preview = sub.add_parser("test", help="open a standalone synthetic, read-only test website (never touches live training)")
    preview.add_argument("--no-browser", action="store_true", help="print the preview URL without opening a tab")
    preview.add_argument("--port", type=int, default=8900, help="preview-only TCP port (default 8900)")
    storage = sub.add_parser("storage", help="audit local disk use or explicitly prune Python caches")
    storage.add_argument("mode", nargs="?", choices=("scan", "clean", "reclaim-trades"), default="scan")
    storage.add_argument("--top", type=int, default=15, help="largest files to display")
    storage.add_argument("--root", type=Path, default=None, help="project root (default: this installation)")
    storage.add_argument("--json", action="store_true", help="print a JSON report")
    storage.add_argument("--apply", action="store_true", help="delete caches (clean only)")
    args = parser.parse_args(argv)

    if args.command == "storage":
        from .storage_maintenance import main as storage_main
        storage_args = [args.mode, "--top", str(args.top)]
        if args.root is not None:
            storage_args.extend(("--root", str(args.root)))
        if args.json:
            storage_args.append("--json")
        if args.apply:
            storage_args.append("--apply")
        return storage_main(storage_args)

    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    if args.command == "test":
        from .bootstrap.preview_site import run_test_preview
        # READ ONLY: the optional image is the only path consulted. No locks,
        # trainer, predictor, settlement poller, credentials or database opened.
        image = BootstrapSettings().bootstrap_dir / "assets" / "kalshiedge-neon-city.webp"
        return run_test_preview(
            port=args.port, open_browser=not args.no_browser, asset_path=image,
        )
    return start(port=args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    raise SystemExit(main())

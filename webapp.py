#!/usr/bin/env python3
"""Local web UI for the AKTA IMAC / SEC chromatogram scripts.

The plotting itself stays in `imac_analysis.py`, `sec_analysis.py` and
`overlay_analysis.py`. This file only collects the parameters, feeds them into
those modules and serves the resulting figures to the browser.

Usage
-----
    python webapp.py            # open http://127.0.0.1:8765
    python webapp.py --open     # ... and open the browser automatically
    python webapp.py --port 9000 --no-open
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
WORK_ROOT = HERE / "temp"
EXAMPLES = HERE / "examples"
PICKER_LOCK = threading.Lock()

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import imac_analysis  # noqa: E402
import overlay_analysis  # noqa: E402
import sec_analysis  # noqa: E402

MODULES = {"imac": imac_analysis, "sec": sec_analysis}

LOCK = threading.Lock()
JOBS_LOCK = threading.Lock()
JOBS: dict[str, dict] = {}
MAX_JOBS = 20
IGNORED_NAMES = {"log.md", "overlay_log.md"}


def _number(value, label: str):
    """Empty / None means 'automatic' (None); anything else must parse."""
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        result = float(value)
        if isinstance(value, bool) or not math.isfinite(result):
            raise ValueError
        return result
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{label} must be a number, got {value!r}") from None


def _pair(low_value, high_value, label: str, require_both: bool = False):
    """One missing bound stays automatic; the analysis scripts fill it in."""
    low = _number(low_value, f"{label} lower bound")
    high = _number(high_value, f"{label} upper bound")
    if low is None and high is None:
        return None
    if require_both and (low is None or high is None):
        raise ValueError(f"{label}: give both bounds or leave both empty.")
    if low is not None and high is not None and not low < high:
        raise ValueError(f"{label}: lower bound must be smaller than upper bound.")
    return (low, high)


def _bounded(value, low: float, high: float, label: str, default: float) -> float:
    number = _number(value, label)
    if number is None:
        return default
    if not low <= number <= high:
        raise ValueError(f"{label} must be between {low:g} and {high:g}.")
    return number


def _resolve_style(payload: dict) -> dict:
    """Figure settings for one figure; missing values keep the module default."""
    family = str(payload.get("font_family") or "").strip()
    grid = payload.get("grid")
    style = {
        "font_family": family or None,
        "font_size": _bounded(payload.get("font_size"), 6, 120, "Font size", 26.0),
        "tick_size": _bounded(payload.get("tick_size"), 4, 120, "Tick size", 20.0),
        "legend_size": _bounded(payload.get("legend_size"), 4, 120, "Legend size", 20.0),
        "line_width": _bounded(payload.get("line_width"), 0.5, 20, "Line width", 3.5),
        "dpi": int(_bounded(payload.get("dpi"), 50, 1200, "DPI", 300)),
        "width": _bounded(payload.get("width"), 3, 40, "Figure width", 12.0),
        "height": _bounded(payload.get("height"), 3, 40, "Figure height", 10.0),
        "grid": None if grid is None else bool(grid),
    }
    if style["width"] * style["height"] * style["dpi"] ** 2 > 64_000_000:
        raise ValueError("Figure exceeds 64 megapixels. Reduce DPI or figure dimensions.")
    return style


def _job_dir() -> Path:
    """Each run gets its own folder inside the app folder, not the system temp."""
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    while True:
        candidate = WORK_ROOT / f"run-{uuid.uuid4().hex[:10]}"
        try:
            candidate.mkdir(parents=False, exist_ok=False)
            return candidate
        except FileExistsError:
            continue


def _safe_name(name: str) -> str:
    cleaned = Path(str(name)).name.strip() or "chromatogram.csv"
    for bad in '<>:"/\\|?*':
        cleaned = cleaned.replace(bad, "_")
    return cleaned


def _unique_name(work: Path, name: str) -> Path:
    """Two runs with the same file name must not overwrite each other."""
    target = work / name
    stem, suffix = target.stem, target.suffix
    counter = 2
    while target.exists():
        target = work / f"{stem}_{counter}{suffix}"
        counter += 1
    return target


def _stage_files(payload: dict) -> tuple[Path, list[Path]]:
    """Copy the uploaded files (or the given paths) into a private work folder."""
    work = _job_dir()
    try:
        return work, _copy_inputs(payload, work)
    except Exception:
        shutil.rmtree(work, ignore_errors=True)
        raise


def _copy_inputs(payload: dict, work: Path) -> list[Path]:
    uploads = payload.get("files") or []
    if not isinstance(uploads, list) or not isinstance(payload.get("paths", []), list):
        raise ValueError("Files and paths must be lists.")
    if not uploads and payload.get("csv_b64"):
        uploads = [{"name": payload.get("csv_name"), "b64": payload.get("csv_b64")}]
    paths = [str(item).strip() for item in (payload.get("paths") or []) if str(item).strip()]
    if payload.get("csv_path"):
        paths.append(str(payload["csv_path"]).strip())

    staged: list[Path] = []
    for item in uploads:
        if not isinstance(item, dict):
            raise ValueError("Invalid upload.")
        name = _safe_name(item.get("name") or "chromatogram.csv")
        if not name.lower().endswith(".csv"):
            name += ".csv"
        target = _unique_name(work, name)
        try:
            target.write_bytes(base64.b64decode(item.get("b64") or "", validate=True))
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"Uploaded file could not be decoded: {exc}") from None
        staged.append(target)

    for item in paths:
        source = Path(item).expanduser()
        if source.suffix.lower() != ".csv":
            raise ValueError("Choose a CSV file.")
        if not source.is_absolute():
            source = HERE / source
        if not source.is_file():
            raise ValueError(f"CSV path not found: {source}")
        target = _unique_name(work, _safe_name(source.name))
        shutil.copy2(source, target)
        staged.append(target)

    if not staged:
        raise ValueError("Choose a CSV file or give a path to one.")
    for target in staged:
        if target.stat().st_size == 0:
            raise ValueError(f"{target.name} is empty.")
    return staged


def _collect_files(work: Path, csv_files: list[Path], job_id: str) -> list[dict]:
    files = []
    skip = {item.name for item in csv_files} | IGNORED_NAMES
    for item in sorted(work.iterdir()):
        if not item.is_file() or item.name in skip:
            continue
        suffix = item.suffix.lower()
        if suffix in {".jpg", ".jpeg", ".png"}:
            kind = "image"
        elif suffix in {".html", ".htm"}:
            kind = "report"
        else:
            kind = "other"
        files.append(
            {
                "name": item.name,
                "kind": kind,
                "size": item.stat().st_size,
                "url": f"/api/artifact?job={job_id}&name={quote(item.name)}",
            }
        )
    return files


def _finish(work: Path, job_id: str, csv_files: list[Path], payload: dict, log_text: str, extra: dict | None = None) -> dict:
    files = _collect_files(work, csv_files, job_id)
    outdir = (payload.get("outdir") or "").strip()
    saved_to = work.resolve()
    try:
        if outdir:
            destination = Path(outdir).expanduser().resolve()
            destination.mkdir(parents=True, exist_ok=True)
            for entry in files:
                shutil.copy2(work / entry["name"], destination / entry["name"])
            saved_to = destination
    except OSError as exc:
        shutil.rmtree(work, ignore_errors=True)
        raise ValueError(f"Cannot save output files: {exc}") from None

    with JOBS_LOCK:
        JOBS[job_id] = {"dir": work, "files": {entry["name"] for entry in files}}
        while len(JOBS) > MAX_JOBS:
            old_id = next(iter(JOBS))
            shutil.rmtree(JOBS.pop(old_id)["dir"], ignore_errors=True)

    result = {"ok": True, "job": job_id, "files": files, "log": log_text,
              "saved_to": str(saved_to), "temporary": not bool(outdir)}
    if extra:
        result.update(extra)
    return result


def _run_single(payload: dict) -> dict:
    technique = str(payload.get("technique") or "imac").lower()
    if technique not in MODULES:
        raise ValueError("technique must be 'imac' or 'sec'.")
    module = MODULES[technique]

    x_limits = _pair(payload.get("x_min"), payload.get("x_max"), "Volume range")
    uv_limits = _pair(payload.get("uv_min"), payload.get("uv_max"), "UV range")
    elution = (_pair(payload.get("elution_min"), payload.get("elution_max"), "Elution window", require_both=True)
               if technique == "imac" else None)

    fraction_y = _number(payload.get("fraction_label_y"), "Fraction label offset")
    style = _resolve_style(payload)

    if elution is not None and x_limits is not None:
        low = x_limits[0] if x_limits[0] is not None else float("-inf")
        high = x_limits[1] if x_limits[1] is not None else float("inf")
        if elution[0] < low or elution[1] > high:
            raise ValueError("The elution window must lie inside the volume range.")

    work, csv_files = _stage_files(payload)
    if len(csv_files) != 1:
        shutil.rmtree(work, ignore_errors=True)
        raise ValueError("Choose one CSV or switch to Overlay runs.")
    job_id = uuid.uuid4().hex[:12]

    stdout = io.StringIO()
    error = None
    with LOCK:
        module.STYLE = dict(module.STYLE_DEFAULTS)
        module.apply_style(**style)
        module.X_LIMITS = x_limits
        module.UV_Y_LIMITS = uv_limits
        module.FRACTION_LABEL_Y = -0.065 if fraction_y is None else fraction_y
        if hasattr(module, "ELUTION_WINDOW"):
            module.ELUTION_WINDOW = elution
        try:
            with contextlib.redirect_stdout(stdout):
                module.main(files=[str(csv_files[0])])
        except Exception as exc:  # noqa: BLE001
            error = f"{type(exc).__name__}: {exc}"
            module.plt.close("all")

    log_file = work / "log.md"
    log_text = log_file.read_text(encoding="utf-8", errors="replace") if log_file.is_file() else stdout.getvalue()

    if error:
        shutil.rmtree(work, ignore_errors=True)
        return {"ok": False, "error": error, "log": log_text}

    return _finish(
        work,
        job_id,
        csv_files,
        payload,
        log_text,
        {
            "technique": technique,
            "csv": ", ".join(item.name for item in csv_files),
            "settings": {
                "x_limits": x_limits,
                "uv_limits": uv_limits,
                "elution_window": elution,
                "fraction_label_y": -0.065 if fraction_y is None else fraction_y,
                **style,
            },
        },
    )


def _run_overlay(payload: dict) -> dict:
    x_limits = _pair(payload.get("x_min"), payload.get("x_max"), "Volume range")
    uv_limits = _pair(payload.get("uv_min"), payload.get("uv_max"), "UV range")
    style = _resolve_style(payload)
    normalise = bool(payload.get("normalise"))
    labels = [str(item).strip() for item in (payload.get("labels") or []) if str(item).strip()]
    colours = [str(item).strip() for item in (payload.get("colors") or []) if str(item).strip()]

    work, csv_files = _stage_files(payload)
    if len(csv_files) < 2:
        shutil.rmtree(work, ignore_errors=True)
        raise ValueError("Overlay needs at least two CSV files.")

    job_id = uuid.uuid4().hex[:12]
    lines: list[str] = []
    error = None
    try:
        with LOCK, contextlib.ExitStack() as cleanup:
            cleanup.callback(overlay_analysis.plt.close, "all")
            overlay_analysis.STYLE = dict(overlay_analysis.STYLE_DEFAULTS)
            overlay_analysis.apply_style(**style)
            overlay_analysis.X_LIMITS = x_limits
            overlay_analysis.UV_Y_LIMITS = uv_limits
            overlay_analysis.NORMALISE = normalise
            traces = [overlay_analysis.load_trace(item) for item in csv_files]
            overlay_analysis.style_plot()
            overlay_analysis.plot_overlay(
                traces, work / "overlay.jpg", labels or None, colours or None, show_labels=False
            )
            overlay_analysis.plot_overlay(
                traces, work / "overlay_noted.jpg", labels or None, colours or None, show_labels=True
            )
            lines = [f"Overlaid {len(traces)} runs."]
            lines += overlay_analysis.summarise(traces, labels or None)
            lines.append("Saved: overlay.jpg")
            lines.append("Saved: overlay_noted.jpg")
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"

    if error:
        shutil.rmtree(work, ignore_errors=True)
        return {"ok": False, "error": error, "log": "\n".join(lines)}

    (work / "overlay_log.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return _finish(
        work,
        job_id,
        csv_files,
        payload,
        "\n".join(lines),
        {
            "technique": "overlay",
            "csv": ", ".join(item.name for item in csv_files),
            "settings": {"x_limits": x_limits, "uv_limits": uv_limits, "normalise": normalise, **style},
        },
    )


def _examples() -> list[dict]:
    if not EXAMPLES.is_dir():
        return []
    return [
        {"name": item.name, "path": str(item.resolve())}
        for item in sorted(EXAMPLES.iterdir())
        if item.is_file() and not item.is_symlink() and item.suffix.lower() == ".csv"
    ]


def _pick_files(multiple: bool) -> list[str]:
    # Tk needs its own main thread. A short-lived process also avoids keeping a
    # hidden Tk root alive in the HTTP server on macOS and Windows.
    if not PICKER_LOCK.acquire(blocking=False):
        raise ValueError("A file chooser is already open.")
    try:
        command = [sys.executable, str(HERE / "pick_csv.py"), str(EXAMPLES if EXAMPLES.is_dir() else HERE)]
        if multiple:
            command.append("--multiple")
        result = subprocess.run(command, capture_output=True, timeout=300)
        if result.returncode:
            raise ValueError("Local chooser unavailable. Use Browser upload or paste a path.")
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        raise ValueError("File chooser timed out.") from None
    finally:
        PICKER_LOCK.release()


def _store_uploads(files, root: Path) -> list[str]:
    if not isinstance(files, list) or not files:
        raise ValueError("Choose at least one CSV.")
    work = root / uuid.uuid4().hex[:12]
    work.mkdir()
    try:
        return [str(path.resolve()) for path in _copy_inputs({"files": files}, work)]
    except Exception:
        shutil.rmtree(work, ignore_errors=True)
        raise


def _defaults() -> dict:
    return {
        "imac": dict(imac_analysis.STYLE_DEFAULTS),
        "sec": dict(sec_analysis.STYLE_DEFAULTS),
        "overlay": dict(overlay_analysis.STYLE_DEFAULTS),
        "palette": list(overlay_analysis.PALETTE),
        "examples": _examples(),
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "AKTAWeb/2.0"

    def log_message(self, fmt, *args):  # keep the console readable
        pass

    def _send(self, code: int, body: bytes, content_type: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, payload: dict):
        self._send(code, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        route = parsed.path

        if route in ("/", "/index.html"):
            index = STATIC / "index.html"
            if not index.is_file():
                self._json(500, {"ok": False, "error": "static/index.html is missing."})
                return
            self._send(200, index.read_bytes(), "text/html; charset=utf-8")
            return

        if route == "/api/defaults":
            self._json(200, _defaults())
            return

        if route.startswith("/static/"):
            target = (STATIC / route[len("/static/"):]).resolve()
            if STATIC not in target.parents or not target.is_file():
                self._json(404, {"ok": False, "error": "not found"})
                return
            ctype = "text/plain; charset=utf-8"
            if target.suffix == ".css":
                ctype = "text/css; charset=utf-8"
            elif target.suffix == ".js":
                ctype = "application/javascript; charset=utf-8"
            self._send(200, target.read_bytes(), ctype)
            return

        if route == "/api/artifact":
            query = parse_qs(parsed.query)
            job_id = (query.get("job") or [""])[0]
            name = (query.get("name") or [""])[0]
            job = JOBS.get(job_id)
            if not job or name not in job["files"]:
                self._json(404, {"ok": False, "error": "artifact not found"})
                return
            target = job["dir"] / name
            if not target.is_file():
                self._json(404, {"ok": False, "error": "artifact missing on disk"})
                return
            suffix = target.suffix.lower()
            if suffix in {".jpg", ".jpeg"}:
                ctype = "image/jpeg"
            elif suffix == ".png":
                ctype = "image/png"
            elif suffix in {".html", ".htm"}:
                ctype = "text/html; charset=utf-8"
            else:
                ctype = "text/plain; charset=utf-8"
            self._send(200, target.read_bytes(), ctype)
            return

        self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self):  # noqa: N802
        origin = self.headers.get("Origin")
        if origin and origin != "http://" + self.headers.get("Host", ""):
            self._json(403, {"ok": False, "error": "Cross-origin request refused."})
            return
        route = urlparse(self.path).path
        if route not in ("/api/render", "/api/overlay", "/api/pick", "/api/upload", "/api/shutdown"):
            self._json(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self._json(400, {"ok": False, "error": "empty request"})
            return
        if length > 256 * 1024 * 1024:
            self._json(413, {"ok": False, "error": "request too large"})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Expected a JSON object.")
        except Exception as exc:  # noqa: BLE001
            self._json(400, {"ok": False, "error": f"bad JSON: {exc}"})
            return

        try:
            if route == "/api/shutdown":
                self._json(200, {"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            if route == "/api/pick":
                if self.client_address[0] not in ("127.0.0.1", "::1"):
                    raise ValueError("Use the file chooser on the local machine.")
                result = {"ok": True, "paths": _pick_files(bool(payload.get("multiple")))}
            elif route == "/api/upload":
                paths = _store_uploads(payload.get("files"), self.server.upload_root)
                result = {"ok": True, "paths": paths}
            else:
                result = _run_overlay(payload) if route == "/api/overlay" else _run_single(payload)
        except ValueError as exc:
            self._json(400, {"ok": False, "error": str(exc)})
            return
        except Exception as exc:  # noqa: BLE001
            self._json(500, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            return
        self._json(200 if result.get("ok") else 422, result)


class PlotServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Local web UI for the AKTA IMAC/SEC plotting scripts.")
    parser.add_argument("--host", default="127.0.0.1", help="interface to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="port to listen on (default: 8765)")
    parser.add_argument("--open", action="store_true", help="open the browser once the server is up")
    parser.add_argument("--no-open", action="store_true", help="never open the browser")
    parser.add_argument("--csv", help="preload this CSV in the page and build its figures on load")
    args = parser.parse_args(argv)

    try:
        server = PlotServer((args.host, args.port), Handler)
    except OSError as exc:
        raise SystemExit(f"Cannot listen on port {args.port}: {exc}. Try --port {args.port + 1}.") from None
    url = f"http://{args.host}:{args.port}/"
    if args.csv:
        url += "?csv=" + quote(str(Path(args.csv).expanduser().resolve()))
    print(f"AKTA chromatography web UI running at {url}")
    print("Press Ctrl+C to stop.")
    if args.open and not args.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    WORK_ROOT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=WORK_ROOT, prefix="uploads-") as folder:
        server.upload_root = Path(folder)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")
        finally:
            server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

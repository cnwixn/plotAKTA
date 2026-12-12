#!/usr/bin/env python3
"""One-click launcher: build a private environment, then start the web page.

Works the same way on Windows, macOS and Linux:

    python launch.py              # first run creates .venv and installs pandas + matplotlib
    python launch.py --port 9000  # then starts the page on another port

The start.bat / start.sh / start.command files beside this one call it, so a
double-click (Windows, macOS) or ./start.sh (Linux) is enough.

Options that matter on a first run:
    --reinstall     throw the private environment away and install again
    --no-venv       use the Python that is running this script, no private environment
    --no-open       do not open the browser
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import venv
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENV_DIR = HERE / ".venv"
REQUIREMENTS = HERE / "requirements.txt"
WHEELS = HERE / "wheels"
MARKER = VENV_DIR / ".deps-installed"
MIN_PYTHON = (3, 9)


def venv_python() -> Path:
    if os.name == "nt":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def run(command: list[str], **kwargs) -> int:
    print("+", " ".join(str(part) for part in command), flush=True)
    return subprocess.call([str(part) for part in command], **kwargs)


def dependencies_ready(python: str) -> bool:
    probe = [python, "-c", "import pandas, matplotlib"]
    return subprocess.call(probe, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0


def ensure_environment(use_venv: bool, reinstall: bool) -> str:
    if not use_venv:
        if dependencies_ready(sys.executable):
            return sys.executable
        raise SystemExit(
            "pandas and matplotlib are not installed for this Python.\n"
            "Install them with:  python -m pip install -r requirements.txt\n"
            "or run without --no-venv to have this launcher build a private environment."
        )

    if reinstall or not VENV_DIR.exists():
        if subprocess.call([sys.executable, "-m", "ensurepip", "--version"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL):
            raise SystemExit("This Python lacks ensurepip. Install python3-venv or use --no-venv.")

    if reinstall and VENV_DIR.exists():
        import shutil

        print(f"Removing {VENV_DIR} ...")
        shutil.rmtree(VENV_DIR, ignore_errors=True)

    if not VENV_DIR.exists():
        print(f"Creating a private environment in {VENV_DIR} ...")
        try:
            venv.EnvBuilder(with_pip=True, clear=False).create(VENV_DIR)
        except (OSError, subprocess.CalledProcessError) as exc:
            raise SystemExit(f"Could not set up .venv. Check python3-venv, then run --reinstall. {exc}") from None

    python = str(venv_python())
    if not Path(python).exists():
        raise SystemExit(f"The private environment is incomplete: {python} is missing.")

    if dependencies_ready(python):
        return python
    if subprocess.call([python, "-m", "pip", "--version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL):
        if run([python, "-m", "ensurepip", "--upgrade"]):
            raise SystemExit("Missing pip. Install python3-venv and retry with --reinstall.")

    # No pip self-upgrade: it is not needed for the two libraries below and it
    # is the step that tends to hang behind a proxy.
    if WHEELS.is_dir() and any(WHEELS.glob("*.whl")):
        print(f"Installing from the offline wheel folder {WHEELS} ...")
        code = run(
            [
                python, "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
                "--no-cache-dir", "--no-index", "--find-links", str(WHEELS), "-r", str(REQUIREMENTS),
            ]
        )
    else:
        code = run(
            [
                python, "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
                "--no-cache-dir", "-r", str(REQUIREMENTS),
            ]
        )

    if code != 0 or not dependencies_ready(python):
        raise SystemExit(
            "Installing pandas and matplotlib failed.\n"
            "Check the network, or put the wheel files in a 'wheels' folder beside launch.py\n"
            "and run this launcher again - it installs from there."
        )

    MARKER.write_text("installed\n", encoding="utf-8")
    return python


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Start the AKTA chromatography web page.")
    parser.add_argument("--host", default="127.0.0.1", help="interface to bind (default: 127.0.0.1)")
    parser.add_argument("--port", default="8765", help="port to listen on (default: 8765)")
    parser.add_argument("--open", action="store_true", help="open the browser (the web page does this anyway)")
    parser.add_argument("--no-open", action="store_true", help="do not open the browser")
    parser.add_argument("--csv", help="preload this CSV and build its figures on load")
    parser.add_argument("--reinstall", action="store_true", help="rebuild the private environment")
    parser.add_argument("--no-venv", action="store_true", help="use the running Python, no private environment")
    args = parser.parse_args(argv)

    if sys.version_info < MIN_PYTHON:
        raise SystemExit(
            f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer is required; this is "
            f"{sys.version_info.major}.{sys.version_info.minor}."
        )

    python = ensure_environment(use_venv=not args.no_venv, reinstall=args.reinstall)

    command = [python, str(HERE / "webapp.py"), "--host", str(args.host), "--port", str(args.port)]
    if args.csv:
        command += ["--csv", args.csv]
    if not args.no_open:
        command.append("--open")

    print()
    print(f"Serving the page at http://{args.host}:{args.port}/   (Ctrl+C stops it)")
    print()
    try:
        return run(command)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

# Working on plotAKTA

## Code map

- `akta_io.py` reads tab-delimited exports, detects encodings and pairs named channels with their units. Preserve the distinction between UV 280, UV 280 Cut and other wavelengths.
- `imac_analysis.py`, `sec_analysis.py` and `overlay_analysis.py` own the figures and CLI options. Keep the CLI and web results consistent.
- `webapp.py` stages inputs, stores generated files and serializes plotting. Matplotlib and the analysis modules share process state. Reset settings for each job and close figures on errors.
- `static/index.html` contains the browser UI. `launch.py` creates the private environment and opens the local server.

## Run and verify

Use a disposable virtual environment from the repository root. With its Python selected, run

```sh
python -m pip install -r requirements.txt
python -m pip check
python -m unittest discover -s tests -v
python launch.py --no-venv --no-open --port 8765
```

Open <http://127.0.0.1:8765>. Render one IMAC and one SEC example, then overlay the synthetic SEC runs. Check the clean and annotated images, the single-run HTML report and the log. Switch modes and reset settings while a request is pending. Confirm that an output folder contains generated files only and that an existing CSV remains unchanged.

Keep Python 3.8 support. Check dependency or launcher changes with both 3.8 and a modern interpreter in separate environments. The 3.8 pins in `requirements.txt` are intentional. Test first launch in a fresh copy with no `.venv`. The launcher reuses an existing environment. Use `--reinstall` only on a disposable environment because it removes the project's `.venv`.

## Before committing

Use synthetic fixtures from `examples/`. Keep real exports, generated reports, temporary jobs, local paths, usernames and credentials out of Git. Use English for UI text and documentation. Review `git status --short` and `git diff --check`. Record the Python versions and test results, including any skipped checks.

import base64
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import akta_io
import launch
import overlay_analysis as overlay
import webapp


class PlotTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        work = patch.multiple(webapp, WORK_ROOT=self.root / "work", JOBS={})
        work.start()
        self.addCleanup(work.stop)

    def test_launcher_accepts_python_38(self):
        with patch.object(launch.sys, "version_info", (3, 8, 20)), \
                patch.object(launch, "ensure_environment", return_value="python"), \
                patch.object(launch, "run", return_value=0) as run:
            self.assertEqual(launch.main(["--no-open"]), 0)
        self.assertIn(str(launch.HERE / "webapp.py"), run.call_args[0][0])

    def test_local_inputs_and_preview_location(self):
        example = Path(webapp._examples()[0]["path"])
        self.assertEqual(example.parent, webapp.EXAMPLES.resolve())
        with patch.object(webapp.subprocess, "run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = b"[]"
            self.assertEqual(webapp._pick_files(True), [])
            self.assertEqual(run.call_args[0][0][-2:], [str(webapp.EXAMPLES), "--multiple"])
        files = [{"name": example.name, "b64": base64.b64encode(example.read_bytes()).decode()}]
        path = Path(webapp._store_uploads(files, self.root)[0])
        self.assertTrue(path.is_absolute())
        self.assertEqual(path.read_bytes(), example.read_bytes())
        result = webapp._run_single(dict(csv_path=str(path), dpi=60))
        self.assertTrue(result["temporary"])
        for item in result["files"]:
            self.assertTrue((Path(result["saved_to"]) / item["name"]).is_file())

    def test_text_encodings_and_decimal_comma(self):
        path = self.root / "input.csv"
        source = "Run\nUV 280\t\nml\tmAU\n1,5\t2,25\n2\tinf\n"
        source += " " * (len(source) % 2)
        for encoding in ("utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be"):
            with self.subTest(encoding=encoding):
                path.write_bytes(source.encode(encoding))
                df = akta_io.read_table(path)
                channels, header = akta_io.detect_channels(df, ["UV_280"])
                data = akta_io.extract_series(df, channels["UV_280"], "UV_280", header)
                self.assertEqual(data.iloc[0].tolist(), [1.5, 2.25])
                self.assertEqual(data.dropna().shape[0], 1)

    def test_unrelated_uv_values_are_not_paired(self):
        path = self.root / "input.csv"
        for name in ("UV 214", "UV 280 Cut"):
            path.write_text(f"UV 280\t{name}\nml\tmAU\n1\t23\n")
            with self.assertRaisesRegex(ValueError, "missing"):
                akta_io.detect_channels(akta_io.read_table(path), ["UV_280"])

    def test_invalid_limits(self):
        for payload in ({"dpi": "NaN"}, {"uv_max": "inf"}, {"x_min": 3, "x_max": 1},
                        {"dpi": 1200, "height": 40, "width": 40}):
            with self.assertRaises(ValueError):
                webapp._run_single(dict(payload, csv_path="examples/sec_run_a.csv"))

    def test_failed_staging_cleans_up(self):
        for payload in ({"csv_b64": "??"}, {"paths": ["file.txt"]},
                        {"paths": ["examples/imac_run_a.csv"] * 2}):
            with self.assertRaises(ValueError):
                webapp._run_single(payload)
            self.assertFalse(list(webapp.WORK_ROOT.iterdir()))

    def test_output_does_not_overwrite_input_and_style_resets(self):
        sentinel = self.root / "data.CSV"
        sentinel.write_bytes(b"original")
        for mode in ("imac", "sec"):
            content = (webapp.EXAMPLES / f"{mode}_run_a.csv").read_bytes()
            request = dict(csv_name=sentinel.name, csv_b64=base64.b64encode(content).decode(),
                           dpi=60, technique=mode, outdir=str(self.root))
            if mode == "sec":
                request["elution_min"] = "hidden"
            module = webapp.MODULES[mode]
            result = webapp._run_single(dict(request, grid=not module.STYLE_DEFAULTS["grid"]))
            self.assertTrue(result["ok"], result.get("error"))
            self.assertEqual(sentinel.read_bytes(), b"original")
            self.assertEqual(Path(result["saved_to"]), self.root.resolve())
            self.assertFalse(result["temporary"])
            self.assertEqual(sum(item["kind"] == "image" for item in result["files"]), 2)
            self.assertNotEqual(module.STYLE["grid"], module.STYLE_DEFAULTS["grid"])
            self.assertTrue(webapp._run_single(request)["ok"])
            self.assertEqual(module.STYLE["grid"], module.STYLE_DEFAULTS["grid"])

    def test_overlay_limits_and_error_recovery(self):
        paths = ["examples/sec_run_a.csv", "examples/sec_run_b.csv"]
        bad = webapp._run_overlay(dict(paths=paths, colors=["invalid"], dpi=60))
        self.assertFalse(bad["ok"])
        self.assertEqual(overlay.plt.get_fignums(), [])
        result = webapp._run_overlay(dict(paths=paths, normalise=True, uv_min=-0.2, dpi=60))
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(overlay._limits([overlay.load_trace(webapp.HERE / paths[0])])[1],
                         (-0.2, 1.05))
        self.assertEqual(len(result["files"]), 2)

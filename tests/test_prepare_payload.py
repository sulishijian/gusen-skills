"""Local synthetic fixtures only. Run with python -m unittest discover -s tests."""

import base64
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from PIL import Image
except ImportError:
    Image = None

SCRIPT = Path(__file__).resolve().parents[1] / "skills/wms/wms-oxr/scripts/prepare_payload.py"
spec = importlib.util.spec_from_file_location("prepare_payload", SCRIPT)
payload = importlib.util.module_from_spec(spec)
spec.loader.exec_module(payload)


class PayloadTests(unittest.TestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.folder = Path(private.name)
        self.source = self.folder / "样例 01.PDF"
        self.source.write_bytes(b"%PDF-1.4\n%%EOF\n")
        self.output = self.folder / "parameters.json"

    def test_cli_retains_bytes_and_prints_only_metrics(self):
        data = self.source.read_bytes()
        encoded = base64.b64encode(data).decode("ascii")
        run = subprocess.run(
            [sys.executable, SCRIPT, self.source, self.output, "--max-base64-chars", str(len(encoded))],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(run.stderr, "")
        self.assertEqual(json.loads(run.stdout), {
            "original_bytes": len(data), "prepared_bytes": len(data),
            "base64_chars": len(encoded), "converted_to_jpeg": False,
        })
        self.assertEqual(json.loads(self.output.read_text(encoding="utf-8")), {
            "fileName": self.source.name, "file": encoded,
        })
        if os.name == "posix":
            self.assertEqual(self.output.stat().st_mode & 0o077, 0)

    def test_bad_inputs_leave_no_parameter_file(self):
        for name, data in [
            ("empty.pdf", b""), ("bad.png", b"%PDF-1.4\n"),
            ("bad.webp", b"RIFF0000WAVE"), ("bad.txt", b"hello"),
        ]:
            with self.subTest(name=name):
                source = self.folder / name
                source.write_bytes(data)
                with self.assertRaises(ValueError):
                    payload.prepare(source, self.output, None)
                self.assertFalse(self.output.exists())

    def test_limit_counts_base64_padding(self):
        self.source.write_bytes(b"%PDF-1.4\n%%EOF")
        encoded_len = len(base64.b64encode(self.source.read_bytes()))
        for limit in (3, encoded_len - 1):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                payload.prepare(self.source, self.output, limit)
        self.assertFalse(self.output.exists())

    def test_service_limit_precedes_image_conversion(self):
        source = self.folder / "test.png"
        source.write_bytes(b"\x89PNG\r\n\x1a\n")
        with source.open("ab") as stream:
            stream.truncate(10 * 1024 * 1024 + 1)
        with patch.object(payload, "compact_image") as compact, self.assertRaises(ValueError):
            payload.prepare(source, self.output, None)
        compact.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_preserves_existing_file(self):
        self.output.write_bytes(b"original")
        with self.assertRaises(FileExistsError):
            payload.prepare(self.source, self.output, None)
        self.assertEqual(self.output.read_bytes(), b"original")

    def test_partial_write_is_cleaned_up(self):
        def fail_after_write(data, stream, **kwargs):
            stream.write(data["file"])
            raise OSError("disk full")

        with patch.object(json, "dump", fail_after_write), self.assertRaises(OSError):
            payload.prepare(self.source, self.output, None)
        self.assertFalse(self.output.exists())

    @unittest.skipIf(Image is None, "JPEG conversion requires Pillow")
    def test_single_frame_conversion_keeps_dimensions(self):
        source = self.folder / "sample.bmp"
        Image.new("RGB", (120, 80), "red").save(source)
        metrics = payload.prepare(source, self.output, 2048)
        self.assertTrue(metrics["converted_to_jpeg"])
        params = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(params["fileName"], "sample.jpg")
        self.assertLessEqual(len(params["file"]), 2048)
        with Image.open(io.BytesIO(base64.b64decode(params["file"], validate=True))) as image:
            self.assertEqual((image.format, image.mode, image.size), ("JPEG", "RGB", (120, 80)))

    @unittest.skipIf(Image is None, "TIFF inspection requires Pillow")
    def test_never_discards_extra_frames(self):
        source = self.folder / "multi.tif"
        image = Image.new("RGB", (120, 80))
        image.save(source, save_all=True, append_images=[image])
        with self.assertRaises(ValueError):
            payload.prepare(source, self.output, 2048)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()

"""Offline tests for the direct stress client."""

import argparse
import csv
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

import stress_test as stress


class DirectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        output = redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def test_profiles_and_url(self):
        self.assertEqual([rate for _, rate, _ in stress.REPORT], [5, 30, 50, 1])
        self.assertEqual(sum(d for _, _, d in stress.LIVE), 250)
        for url in ["http://user:secret@host", "file:///tmp", "http://host?key=x", "http://host:abc"]:
            with self.assertRaises(argparse.ArgumentTypeError):
                stress.target(url)

    def test_direct_get_without_redirect_or_control_plane(self):
        with patch("http.client.HTTPConnection") as http, patch("subprocess.Popen") as process:
            conn = http.return_value
            conn.getresponse.return_value.status = 307
            _, code, _, _ = stress.request(stress.target("http://example.invalid:3000"))
            self.assertEqual(code, 307)
            conn.request.assert_called_once_with("GET", "/login")
            conn.request.side_effect = TimeoutError
            _, code, _, error = stress.request(stress.target("http://example.invalid/health"))
            self.assertEqual((code, error), (0, "TimeoutError"))
            conn.request.assert_called_with("GET", "/health")
            process.assert_not_called()

    def test_observed_rate_instead_of_configured_target(self):
        rows = [(i / 10, 200, i) for i in range(1, 20)] + [(3, 503, 100), (10, 0, 4500)]
        phases, intervals = stress.summarize([("High", 50, 0, 20)], rows, 0)
        self.assertEqual(phases[0]["attempts"], 21)
        self.assertEqual(intervals[0]["clientRps"], 2)
        self.assertEqual(intervals[0]["successRps"], 1.9)
        self.assertEqual(intervals[0]["errorPct"], 5)
        self.assertEqual(intervals[0]["p95Ms"], 19)
        self.assertEqual(intervals[1]["errorPct"], 100)

    def test_outage_then_recovery_with_evidence(self):
        with patch.dict(os.environ, EVIDENCE_DIR=str(self.folder)), \
             patch("sys.argv", ["stress_test.py", "--url", "http://private.invalid/login", "--live"]), \
             patch.object(stress, "LIVE", [("High", 4, 1)]), \
             patch("http.client.HTTPConnection") as http, patch("subprocess.Popen") as process:
            conn = http.return_value
            conn.request.side_effect = [ConnectionRefusedError, None, None, None]
            conn.getresponse.return_value.status = 200
            self.assertEqual(stress.main(), 0)
            process.assert_not_called()
        run, = self.folder.iterdir()
        data = json.loads((run / "hasil.json").read_text())
        self.assertEqual((data["ok"], data["failed"]), (3, 1))
        self.assertIsNone(data["vmCount"])
        self.assertFalse(data["scalingVerified"])
        self.assertIn("ConnectionRefusedError", (run / "client.csv").read_text())
        with (run / "stress.csv").open() as file:
            self.assertEqual(next(csv.DictReader(file))["errorPct"], "25.0")
        ElementTree.parse(run / "stress.svg")
        self.assertIn("stress.svg", (run / "laporan.md").read_text())
        for file in run.iterdir():
            self.assertNotIn("private.invalid", file.read_text())

    def test_failed_and_partial_runs_keep_evidence(self):
        for interrupted, expected in [(False, 1), (True, 130)]:
            code = stress.save(self.folder, 0, [("Recovery", 1, 0, 15.5)],
                               [(0, 0, 4500)], 2, interrupted)
            self.assertEqual(code, expected)
            ElementTree.parse(self.folder / "stress.svg")
            self.assertEqual(json.loads((self.folder / "hasil.json").read_text())["skipped"], 2)


if __name__ == "__main__":
    unittest.main()

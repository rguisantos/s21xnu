#!/usr/bin/env python3
import plistlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from s21_store_jobs import inventory, render

LABEL = "com.apple.appstored"


class InventoryTest(unittest.TestCase):
    def test_binary_and_xml_read_only(self):
        script = Path(__file__).with_name("s21_store_jobs.py")
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / "cache"
            baseline = Path(d) / "baseline"
            override = Path(d) / "disabled"
            cache.write_bytes(plistlib.dumps({"LaunchDaemons": {}}, fmt=plistlib.FMT_BINARY))
            baseline.write_bytes(plistlib.dumps({"LaunchDaemons": {"arbitrary": {
                "Label": LABEL, "ProgramArguments": ["PRIVATE"], "MachServices": {"PRIVATE": True}}}}))
            override.write_bytes(plistlib.dumps({LABEL: True, "PRIVATE": True}))
            originals = [p.read_bytes() for p in (cache, baseline, override)]
            result = subprocess.run([sys.executable, str(script), str(cache), "--baseline", str(baseline),
                                     "--disabled", str(override)], capture_output=True, text=True, check=True)
            self.assertIn(LABEL + " | absent | true | - | declared", result.stdout)
            self.assertNotIn("PRIVATE", result.stdout)
            self.assertEqual(originals, [p.read_bytes() for p in (cache, baseline, override)])

    def test_distinguishes_cache_disabled_and_runtime_unknown(self):
        rows = inventory({"LaunchDaemons": {"arbitrary": {"Label": LABEL, "Disabled": True,
                          "MachServices": {"x": True, "y": True}}}}, [{LABEL: False}])
        self.assertEqual(rows[LABEL], ("declared-disabled", "false", "2"))
        self.assertIn("No runtime", render(rows))

    def test_multiple_domains_and_override_conflict(self):
        j = {"Label": LABEL}
        rows = inventory({"LaunchDaemons": {"a": j}, "LaunchAgents": {"b": j}},
                         [{LABEL: True}, {LABEL: False}])
        self.assertEqual(rows[LABEL], ("multiple", "mixed/invalid", "?"))

    def test_invalid_override(self):
        self.assertEqual(inventory({"LaunchDaemons": {}}, [{LABEL: ["secret"]}])[LABEL],
                         ("absent", "mixed/invalid", "-"))

    def test_unknown_no_assumption(self):
        self.assertEqual(inventory({"LaunchDaemons": {}})[LABEL], ("absent", "unknown", "-"))

    def test_invalid_cache(self):
        for cache in ({}, {"LaunchDaemons": []}):
            with self.assertRaises(ValueError):
                inventory(cache)


if __name__ == "__main__":
    unittest.main()

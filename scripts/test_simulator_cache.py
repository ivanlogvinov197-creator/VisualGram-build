"""Run with Python 3 and OpenSSL 3 (PREVIEW_OPENSSL may select the executable)."""
import contextlib
import io
import json
import os
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import simulator_cache as cache
from prepare_preview_simulator import runtime_candidates
from preview_health import PreviewHealthMonitor


class SimulatorCacheTests(unittest.TestCase):
    def test_transient_health_failure_recovers(self):
        with patch("builtins.print"):
            check = unittest.mock.Mock(side_effect=[TimeoutError(), None, TimeoutError(), None])
            monitor = PreviewHealthMonitor(check)
            self.assertEqual([monitor.poll() for _ in range(4)], [False, True, False, True])

    def test_persistent_health_failure_stops_session(self):
        monitor = PreviewHealthMonitor(unittest.mock.Mock(side_effect=TimeoutError()))
        self.assertFalse(monitor.poll())
        self.assertFalse(monitor.poll())
        with self.assertRaises(RuntimeError):
            monitor.poll()

    def test_hardware_specific_runtime_cannot_shadow_general_runtime(self):
        prefix = "com.apple.CoreSimulator.SimRuntime."
        values = [{"identifier": prefix + name, "version": version, "isAvailable": available}
                  for name, version, available in [
                      ("iOS-27-2-iPhone19-4", "27.2", True),
                      ("iOS-27-1", "27.1", True),
                      ("iOS-27-2", "27.2", True),
                      ("iOS-28-0", "28.0", False),
                      ("tvOS-27-2", "27.2", True)]]
        self.assertEqual([r["identifier"] for r in runtime_candidates(values)],
                         [prefix + "iOS-27-2", prefix + "iOS-27-1"])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / "preview-cache").mkdir()
        (self.root / "simulator-artifacts").mkdir()
        (self.root / "preview-identity.json").write_text(json.dumps({"base": "xcode27", "source": "tree1"}))
        self.output = self.root / "output.txt"
        self.env = patch.dict(os.environ, {"IPA_EXPORT_PASSWORD": "test-key-" * 8,
                                          "GITHUB_OUTPUT": str(self.output)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def app(self, platform="iPhoneSimulator"):
        path = self.root / "simulator-artifacts/Telegram.ipa"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("Payload/Telegram.app/Info.plist", plistlib.dumps({
                "CFBundleSupportedPlatforms": [platform], "CFBundleIdentifier": "test.app"}))
            archive.writestr("Payload/Telegram.app/Telegram", b"test-executable")
        return path

    def test_app_round_trip(self):
        app = self.app()
        expected = app.read_bytes()
        cache.save_app(self.root)
        app.unlink()
        cache.restore_app(self.root)
        self.assertEqual(expected, app.read_bytes())
        self.assertIn("hit=true", self.output.read_text())

    def test_changed_source_forces_rebuild(self):
        self.app()
        cache.save_app(self.root)
        (self.root / "preview-identity.json").write_text(json.dumps({"base": "xcode27", "source": "tree2"}))
        cache.restore_app(self.root)
        self.assertIn("hit=false", self.output.read_text())
        self.assertFalse((self.root / "simulator-artifacts/Telegram.ipa").exists())

    def test_corrupt_ciphertext_falls_back_without_disclosing_key(self):
        (self.root / "preview-cache/app.enc").write_bytes(b"damaged")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            cache.restore_app(self.root)
        self.assertIn("hit=false", self.output.read_text())
        self.assertNotIn(os.environ["IPA_EXPORT_PASSWORD"], output.getvalue())

    def test_device_build_is_rejected(self):
        self.app("iPhoneOS")
        with self.assertRaises(ValueError):
            cache.save_app(self.root)
        self.assertFalse((self.root / "preview-cache/app.enc").exists())

    def test_bazel_round_trip(self):
        root = self.root / "telegram-sim-cache"
        root.mkdir()
        (root / "action").write_bytes(b"compiled-output")
        cache.save_bazel(self.root)
        (root / "action").unlink()
        root.rmdir()
        cache.restore_bazel(self.root)
        self.assertEqual((root / "action").read_bytes(), b"compiled-output")


if __name__ == "__main__":
    unittest.main()

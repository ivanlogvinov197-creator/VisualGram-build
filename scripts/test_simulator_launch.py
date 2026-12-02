"""Check recording lifecycle and isolated-Simulator boundaries without a Mac."""
import ast
import json
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import record_simulator_launch as launch


UDID = "11111111-2222-3333-4444-555555555555"


class RecordingTests(unittest.TestCase):
    def recorder(self, ready=True, exited=False):
        process = Mock()
        process.poll.return_value = 1 if exited else None
        process.wait.return_value = 0

        def create(*args, **kwargs):
            if ready:
                kwargs["stdout"].write("Recording started\n")
                kwargs["stdout"].flush()
            return process

        return process, create

    def test_recording_is_finalized_after_success(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            movie = root / "startup.mp4"
            process, create = self.recorder()
            with patch.object(launch.subprocess, "Popen", side_effect=create) as popen:
                launch.record_video(UDID, movie, root / "record.log", lambda: movie.write_bytes(b"video"))
            process.send_signal.assert_called_once_with(signal.SIGINT)
            process.wait.assert_called_once_with(timeout=15)
            self.assertIn("--codec=h264", popen.call_args.args[0])
            self.assertNotIn("shell", popen.call_args.kwargs)

    def test_action_failure_still_finalizes_recorder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            process, create = self.recorder()

            def failing_action():
                raise RuntimeError("launch failed")

            with patch.object(launch.subprocess, "Popen", side_effect=create), self.assertRaisesRegex(RuntimeError, "launch failed"):
                launch.record_video(UDID, root / "video.mp4", root / "record.log", failing_action)
            process.send_signal.assert_called_once_with(signal.SIGINT)
            process.wait.assert_called_once_with(timeout=15)

    def test_missing_or_empty_movie_is_rejected(self):
        for empty in (False, True):
            with self.subTest(empty=empty), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                movie = root / "video.mp4"
                process, create = self.recorder()
                with patch.object(launch.subprocess, "Popen", side_effect=create), self.assertRaisesRegex(RuntimeError, "no movie"):
                    launch.record_video(UDID, movie, root / "record.log", lambda: movie.touch() if empty else None)
                process.wait.assert_called_once_with(timeout=15)

    def test_early_recorder_exit_cannot_launch_app(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            process, create = self.recorder(ready=False, exited=True)
            action = Mock()
            with patch.object(launch.subprocess, "Popen", side_effect=create), self.assertRaisesRegex(RuntimeError, "before recording started"):
                launch.record_video(UDID, root / "video.mp4", root / "record.log", action)
            action.assert_not_called()
            process.wait.assert_called_once_with(timeout=15)

    def test_hung_recorder_is_stopped_and_rejected(self):
        process = Mock()
        process.poll.return_value = None
        process.wait.side_effect = [subprocess.TimeoutExpired("record", 15), subprocess.TimeoutExpired("record", 5), 0]
        with self.assertRaisesRegex(RuntimeError, "failed to finalize"):
            launch.stop_recording(process)
        process.send_signal.assert_called_once_with(signal.SIGINT)
        process.terminate.assert_called_once()
        process.kill.assert_called_once()

    def test_only_this_runs_booted_simulator_is_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "duckgram-simulator.txt").write_text(UDID, encoding="utf-8")
            for name, state, accepted in (("DuckGram Preview 123", "Booted", True),
                                          ("Personal iPhone", "Booted", False),
                                          ("DuckGram Preview 122", "Booted", False),
                                          ("DuckGram Preview 123", "Shutdown", False)):
                payload = json.dumps({"devices": {"runtime": [{"udid": UDID, "name": name, "state": state}]}})
                with self.subTest(name=name, state=state), patch.object(launch.subprocess, "check_output", return_value=payload):
                    if accepted:
                        self.assertEqual(launch.fresh_simulator(root, "123"), UDID)
                    else:
                        with self.assertRaisesRegex(RuntimeError, "Refusing"):
                            launch.fresh_simulator(root, "123")

    def test_missing_archive_is_rejected_before_install(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(launch, "fresh_simulator", return_value=UDID), patch.object(launch, "command") as command:
            with self.assertRaisesRegex(RuntimeError, "archive is missing"):
                launch.record_launch(Path(folder), "123")
            command.assert_not_called()

    def test_prepared_branch_skips_existing_install_launch_sequence(self):
        source = (Path(__file__).parent / "run_simulator_preview.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        guarded = next(node for node in tree.body if isinstance(node, ast.If) and ast.unparse(node.test) == "not args.prepared")
        install_branch = "\n".join(ast.unparse(node) for node in guarded.body)
        prepared_branch = "\n".join(ast.unparse(node) for node in guarded.orelse)
        self.assertIn("'install'", install_branch)
        self.assertIn("'launch'", install_branch)
        self.assertIn("'screenshot'", install_branch)
        self.assertNotIn("subprocess", prepared_branch)
        self.assertIn("ui-proof/manifest.json", prepared_branch)


if __name__ == "__main__":
    unittest.main()

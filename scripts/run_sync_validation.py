"""Run the upstream-required sync suite with a runtime installed on this CI Mac."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from prepare_preview_simulator import runtime_candidates
from sync_validation_timing import apply_screen_timing_patch, apply_launch_backoff_timing_patch


def print_test_failures(root):
    """Keep XCTest failures visible even when Bazel suppresses a large test log."""
    for relative in (
        "submodules/TelegramCore/TelegramCoreTests",
        "submodules/TelegramCore/TelegramCoreTestsLeanSyncCore",
    ):
        log = root / "bazel-testlogs" / relative / "test.log"
        if not log.is_file():
            continue
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        selected = set()
        for index, line in enumerate(lines):
            if re.search(r"error:|Test (?:Case|Suite).*failed|failed \(|crash|timed? out|TESTS FAILED", line, re.I):
                selected.update(range(max(0, index - 2), min(len(lines), index + 4)))
        print(f"\nState-sync failure details: {relative}", flush=True)
        # A runner failure can occur before XCTest starts. Retain its final diagnostics too.
        selected.update(range(max(0, len(lines) - 30), len(lines)))
        for index in sorted(selected)[-400:]:
            print(lines[index][:3000], flush=True)


root = Path(sys.argv[1]).resolve()
temporary = Path(os.environ["RUNNER_TEMP"])
runtimes = runtime_candidates(json.loads(subprocess.check_output(
    ["xcrun", "simctl", "list", "runtimes", "--json"], text=True))["runtimes"])
if not runtimes:
    raise RuntimeError("The state-sync suite needs an available iOS Simulator runtime")
version = runtimes[0]["version"]
build = root / "submodules/TelegramCore/BUILD"
original = build.read_bytes()
screen_tests = root / "submodules/TelegramCore/Tests/StateSync/MessageCounterScreensTests.swift"
original_screen_tests = screen_tests.read_bytes()
host_tests = root / "submodules/TelegramCore/Tests/StateSync/LeanSyncCoreHostTests.swift"
original_host_tests = host_tests.read_bytes()
try:
    text = original.decode("utf-8")
    old = '    device_type = "iPhone 17",\n    os_version = "26.5",'
    if text.count(old) != 1:
        raise RuntimeError("TelegramCore test runner definition changed")
    build.write_text(text.replace(old, f'    device_type = "iPhone 17",\n    os_version = "{version}",'),
                     encoding="utf-8", newline="\n")
    screen_tests.write_text(apply_screen_timing_patch(original_screen_tests.decode("utf-8")),
                            encoding="utf-8", newline="\n")
    host_tests.write_text(apply_launch_backoff_timing_patch(original_host_tests.decode("utf-8")),
                          encoding="utf-8", newline="\n")
    print(f"Running upstream state-sync suite on iPhone 17 / iOS {version}", flush=True)
    subprocess.run([
        sys.executable, "build-system/Make/Make.py", "--cacheDir", str(temporary / "telegram-bazel-cache"),
        "test", "--suite", "sync", "--configurationPath", str(temporary / "native-configuration.json"),
        "--codesigningInformationPath", str(temporary / "native-signing"),
    ], cwd=root, check=True)
except subprocess.CalledProcessError:
    print_test_failures(root)
    raise
finally:
    build.write_bytes(original)
    screen_tests.write_bytes(original_screen_tests)
    host_tests.write_bytes(original_host_tests)

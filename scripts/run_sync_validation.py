"""Run the upstream-required sync suite with a runtime installed on this CI Mac."""
import json
import os
from pathlib import Path
import subprocess
import sys

from prepare_preview_simulator import runtime_candidates

root = Path(sys.argv[1]).resolve()
temporary = Path(os.environ["RUNNER_TEMP"])
runtimes = runtime_candidates(json.loads(subprocess.check_output(
    ["xcrun", "simctl", "list", "runtimes", "--json"], text=True))["runtimes"])
if not runtimes:
    raise RuntimeError("The state-sync suite needs an available iOS Simulator runtime")
version = runtimes[0]["version"]
build = root / "submodules/TelegramCore/BUILD"
original = build.read_bytes()
try:
    text = original.decode("utf-8")
    old = '    device_type = "iPhone 17",\n    os_version = "26.5",'
    if text.count(old) != 1:
        raise RuntimeError("TelegramCore test runner definition changed")
    build.write_text(text.replace(old, f'    device_type = "iPhone 17",\n    os_version = "{version}",'),
                     encoding="utf-8", newline="\n")
    print(f"Running upstream state-sync suite on iPhone 17 / iOS {version}", flush=True)
    subprocess.run([
        sys.executable, "build-system/Make/Make.py", "--cacheDir", str(temporary / "telegram-bazel-cache"),
        "test", "--suite", "sync", "--configurationPath", str(temporary / "native-configuration.json"),
        "--codesigningInformationPath", str(temporary / "native-signing"),
    ], cwd=root, check=True)
finally:
    build.write_bytes(original)

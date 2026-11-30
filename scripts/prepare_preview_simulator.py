import json
import os
from pathlib import Path
import subprocess

def simctl(*args):
    return subprocess.check_output(["xcrun", "simctl", *args], text=True)

runtimes = json.loads(simctl("list", "runtimes", "--json"))["runtimes"]
available = [r for r in runtimes if r.get("isAvailable") and r["identifier"].startswith("com.apple.CoreSimulator.SimRuntime.iOS-")]
if not available:
    raise RuntimeError("No installed iOS Simulator runtime on this runner")
runtime = max(available, key=lambda r: tuple(map(int, r["version"].split("."))))
types = json.loads(simctl("list", "devicetypes", "--json"))["devicetypes"]
device_type = next((t for t in types if t["name"] == "iPhone 17 Pro"), None)
if device_type is None:
    device_type = next(t for t in reversed(types) if t["name"].startswith("iPhone") and "Duo" not in t["name"])
udid = simctl("create", "DuckGram Preview " + os.environ["GITHUB_RUN_ID"], device_type["identifier"], runtime["identifier"]).strip()
Path(os.environ["RUNNER_TEMP"], "duckgram-simulator.txt").write_text(udid)
subprocess.run(["xcrun", "simctl", "boot", udid], check=True)
subprocess.run(["xcrun", "simctl", "bootstatus", udid, "-b"], check=True)
print("Preview device", device_type["name"], runtime["version"], udid)

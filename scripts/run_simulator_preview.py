"""Install the simulator build and keep one authenticated browser session alive."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import signal
import subprocess
import time
import urllib.request
from preview_health import PreviewHealthMonitor

parser = argparse.ArgumentParser()
parser.add_argument("--prepared", action="store_true", help="Stream the application already installed and recorded by record_simulator_launch.py")
args = parser.parse_args()

temporary = Path(os.environ["RUNNER_TEMP"])
udid = (temporary / "duckgram-simulator.txt").read_text().strip()
token = os.environ["SERVE_SIM_AUTH_TOKEN"]
if len(token) < 32:
    raise RuntimeError("Preview access key is missing")
serve = temporary / "preview-tools/node_modules/.bin/serve-sim"
if not args.prepared:
    install = temporary / "simulator-app"
    install.mkdir()
    # Preserve executable modes and framework symlinks from the Apple bundle.
    # Python's ZipFile.extractall does not restore Unix executable permissions.
    subprocess.run(["ditto", "-x", "-k", str(temporary / "simulator-artifacts/Telegram.ipa"), str(install)], check=True)
    app = install / "Payload/Telegram.app"
    with (app / "Info.plist").open("rb") as file:
        info = plistlib.load(file)
    if "iPhoneSimulator" not in info.get("CFBundleSupportedPlatforms", []):
        raise RuntimeError("The build is not an iOS Simulator application")
    subprocess.run(["xcrun", "simctl", "install", udid, str(app)], check=True)
    subprocess.run(["xcrun", "simctl", "launch", udid, info["CFBundleIdentifier"]], check=True)
    time.sleep(5)
    subprocess.run(["xcrun", "simctl", "io", udid, "screenshot", str(temporary / "duckgram-preview-first-frame.png")], check=True)
else:
    manifest = json.loads((temporary / "ui-proof/manifest.json").read_text(encoding="utf-8"))
    if manifest.get("udid") != udid or not (temporary / "duckgram-preview-first-frame.png").is_file():
        raise RuntimeError("Prepared preview does not match the recorded Simulator")

def status(state, description, url=None):
    body = {"state": state, "context": "duckgram/simulator", "description": description}
    if url:
        body["target_url"] = url
    request = urllib.request.Request(
        f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/statuses/{os.environ['GITHUB_SHA']}",
        data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"], "Accept": "application/vnd.github+json", "User-Agent": "DuckGram-preview"},
    )
    with urllib.request.urlopen(request, timeout=25) as response:
        response.read()

def fetch(url):
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(request, timeout=25) as response:
        return response.read()


def check_stream_health(verify_selection=False):
    # serve-sim 0.1.49 exposes /api and /helper/<udid>/health.
    # /readyz belongs to a different fork and is not supported here.
    # /api enumerates host devices and can stall under compilation/capture load.
    # Verify selection once at startup; use the cheap per-device health route
    # for periodic checks after that.
    if verify_selection:
        selected = json.loads(fetch("http://127.0.0.1:3200/api"))
        if not selected or selected.get("device") != udid:
            raise RuntimeError("Preview server has not attached to the selected Simulator")
    health = json.loads(fetch(f"http://127.0.0.1:3200/helper/{udid}/health"))
    if health.get("status") != "ok":
        raise RuntimeError("Simulator helper is unhealthy")

processes = []
logs = []
try:
    status("pending", "Starting protected iOS Simulator preview")
    serve_log = (temporary / "serve-sim.log").open("w")
    logs.append(serve_log)
    processes.append(subprocess.Popen([str(serve), udid, "--port", "3200", "--codec", "mjpeg", "--fit"],
        stdout=serve_log, stderr=subprocess.STDOUT, start_new_session=True))
    ready = False
    for _ in range(90):
        if processes[0].poll() is not None:
            raise RuntimeError("Simulator streaming process exited")
        try:
            check_stream_health(verify_selection=True)
            ready = True
            break
        except Exception:
            time.sleep(2)
    if not ready:
        raise RuntimeError("Simulator stream did not become ready")
    tunnel_path = temporary / "cloudflared.log"
    tunnel_log = (temporary / "cloudflared-output.log").open("w")
    logs.append(tunnel_log)
    processes.append(subprocess.Popen(["cloudflared", "tunnel", "--no-autoupdate", "--url",
        "http://127.0.0.1:3200", "--logfile", str(tunnel_path)],
        stdout=tunnel_log, stderr=subprocess.STDOUT, start_new_session=True))
    url = None
    for _ in range(90):
        text = tunnel_path.read_text() if tunnel_path.exists() else ""
        match = re.search(r"https://[a-z0-9-]+[.]trycloudflare[.]com", text)
        if match:
            url = match.group()
            break
        if processes[1].poll() is not None:
            raise RuntimeError("Preview tunnel process exited")
        time.sleep(2)
    if not url:
        raise RuntimeError("Tunnel did not provide a preview address")
    # The URL alone is public status metadata. The access key is never published.
    status("success", "DuckGram Simulator ready for 60 minutes", url)
    print("Authenticated preview is ready", flush=True)
    end = time.monotonic() + 60 * 60
    monitor = PreviewHealthMonitor(check_stream_health)
    while time.monotonic() < end:
        if any(process.poll() is not None for process in processes):
            raise RuntimeError("Preview process stopped unexpectedly")
        if not monitor.poll():
            print("Transient Simulator health check timeout; retrying", flush=True)
        time.sleep(30)
    status("error", "Preview session expired")
except BaseException:
    # Keep diagnostics useful without disclosing bearer keys or GH credentials.
    for name in ("serve-sim.log", "cloudflared-output.log"):
        path = temporary / name
        if path.exists():
            diagnostic = path.read_text(errors="replace")[-10000:]
            for secret in (token, os.environ.get("GH_TOKEN", "")):
                if secret:
                    diagnostic = diagnostic.replace(secret, "[redacted]")
            print(f"Preview diagnostic ({name}):\n{diagnostic}", flush=True)
    try:
        status("error", "Preview session stopped; see workflow diagnostics")
    except Exception:
        pass
    raise
finally:
    for process in reversed(processes):
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
    subprocess.run([str(serve), "--kill", udid], timeout=30, check=False)
    for log in logs:
        log.close()

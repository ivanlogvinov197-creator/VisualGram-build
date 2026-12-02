"""Record an ordinary first launch on this run's fresh, isolated CI Simulator."""
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import signal
import subprocess
import time
import uuid


def command(*args):
    subprocess.run(list(args), check=True, text=True, encoding="utf-8")


def fresh_simulator(temporary, run_id):
    udid = (temporary / "duckgram-simulator.txt").read_text(encoding="utf-8").strip()
    uuid.UUID(udid)
    devices = json.loads(subprocess.check_output(
        ["xcrun", "simctl", "list", "devices", "--json"], text=True, encoding="utf-8"))["devices"]
    matches = [device for group in devices.values() for device in group if device.get("udid") == udid]
    if len(matches) != 1 or matches[0].get("name") != "DuckGram Preview " + run_id or matches[0].get("state") != "Booted":
        raise RuntimeError("Refusing to record anything except this run's fresh booted preview Simulator")
    return udid


def stop_recording(process):
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        raise RuntimeError("Simulator recording failed to finalize after SIGINT") from None


def record_video(udid, movie, log, action):
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            ["xcrun", "simctl", "io", udid, "recordVideo", "--codec=h264", "--force", str(movie)],
            stdout=output, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
        try:
            deadline = time.monotonic() + 15
            while "Recording started" not in log.read_text(encoding="utf-8", errors="replace"):
                if process.poll() is not None:
                    raise RuntimeError("Simulator recorder exited before recording started")
                if time.monotonic() >= deadline:
                    raise RuntimeError("Simulator recording did not start within 15 seconds")
                time.sleep(0.1)
            action()
        finally:
            stop_recording(process)
    if not movie.is_file() or movie.stat().st_size == 0:
        raise RuntimeError("Simulator recording produced no movie")


def record_launch(temporary, run_id):
    udid = fresh_simulator(temporary, run_id)
    archive = temporary / "simulator-artifacts/Telegram.ipa"
    if not archive.is_file():
        raise RuntimeError("The new Simulator application archive is missing")
    install = temporary / "simulator-app"
    install.mkdir()
    command("ditto", "-x", "-k", str(archive), str(install))
    app = install / "Payload/Telegram.app"
    with (app / "Info.plist").open("rb") as file:
        info = plistlib.load(file)
    if "iPhoneSimulator" not in info.get("CFBundleSupportedPlatforms", []):
        raise RuntimeError("The build is not an iOS Simulator application")
    bundle = info.get("CFBundleIdentifier")
    if not isinstance(bundle, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]+", bundle):
        raise RuntimeError("The Simulator application has no valid bundle identifier")
    proof = temporary / "ui-proof"
    proof.mkdir()
    (proof / "expectations.txt").write_text(
        "SpringBoard: yellow duck face, black eyes and orange beak from the supplied icon.\n"
        "Launch: ordinary OS opening animation, then stable native authorization/intro controls.\n"
        "Inspect frames for persistent blank overlays, duplicate content and clipped controls.\n"
        "Use real video timestamps; profile, gifts and NFT physics are outside this unsigned-in check.\n",
        encoding="utf-8")
    command("xcrun", "simctl", "install", udid, str(app))
    time.sleep(1)
    command("xcrun", "simctl", "io", udid, "screenshot", str(proof / "springboard.png"))

    def launch():
        # No auth, demo, activation, account creation or test-server launch arguments.
        time.sleep(0.5)
        command("xcrun", "simctl", "launch", udid, bundle)
        time.sleep(5)
        command("xcrun", "simctl", "io", udid, "screenshot", str(proof / "launch.png"))
        shutil.copyfile(proof / "launch.png", temporary / "duckgram-preview-first-frame.png")

    record_video(udid, proof / "startup.mp4", proof / "recording.log", launch)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, encoding="utf-8").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise RuntimeError("Could not identify the recorded application source commit")
    manifest = {"commit": commit, "build": info.get("CFBundleVersion"),
                "version": info.get("CFBundleShortVersionString"), "bundle": bundle,
                "udid": udid, "run": run_id, "scope": "springboard-and-ordinary-first-launch"}
    (proof / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print("Recorded isolated Simulator icon and first launch; no account was signed in", flush=True)


if __name__ == "__main__":
    record_launch(Path(os.environ["RUNNER_TEMP"]).resolve(), os.environ["GITHUB_RUN_ID"])

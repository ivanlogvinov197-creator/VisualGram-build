"""Encrypted, source/toolchain-specific Simulator app and bounded Bazel disk cache.

Only *.enc files from preview-cache are sent to GitHub's cache service.
Never cache the Simulator data directory, signing assets or private configuration.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import tarfile
import time
import zipfile


def command(*args):
    return subprocess.check_output(args, text=True).strip()


def identity():
    toolchain = {
        "xcode": command("xcodebuild", "-version"),
        "os": command("sw_vers", "-productVersion"),
        "arch": command("uname", "-m"),
        "upstream": "24638bc69bd083981b178dd1e7f921eebbf7fc46",
        "configuration": "debug_sim_arm64",
        "format": 1,
    }
    # Fingerprint private inputs without storing their values in the manifest.
    private = {key: os.environ[key] for key in (
        "TELEGRAM_API_ID", "TELEGRAM_API_HASH", "BUILD_PROVISION_PROFILE_BASE64",
        "IPA_EXPORT_PASSWORD",
    )}
    toolchain["config"] = hashlib.sha256(json.dumps(private, sort_keys=True).encode()).hexdigest()
    base = hashlib.sha256(json.dumps(toolchain, sort_keys=True).encode()).hexdigest()
    source = application_source_identity()
    return {"base": base, "source": source}


def application_source_identity():
    # Streaming helpers/tests/docs do not change the compiled Telegram app.
    def inputs(ref):
        entries = command("git", "ls-tree", "-r", ref, "--", "native", "scripts")
        return "\n".join(line for line in entries.splitlines()
                         if line.split("\t", 1)[1].startswith(("native/", "scripts/apply_native"))
                         or line.endswith("\tscripts/prepare_native.py"))
    current = inputs("HEAD")
    # Preserve the already populated v1 cache when its app inputs are identical.
    baseline = "9bbb80ffc71c29cf628fd34cc1b14061566c06bb"
    exists = subprocess.run(["git", "cat-file", "-e", baseline + "^{commit}"], capture_output=True).returncode == 0
    if exists:
        previous = inputs(baseline)
        if current == previous:
            return command("git", "rev-parse", baseline + "^{tree}")
    return hashlib.sha256(current.encode()).hexdigest()


def crypt(source, destination, decrypt=False):
    if len(os.environ.get("IPA_EXPORT_PASSWORD", "")) < 32:
        raise RuntimeError("Cache encryption key is missing")
    openssl = os.environ.get("PREVIEW_OPENSSL", "openssl")
    args = [openssl, "enc", "-aes-256-cbc", "-salt", "-saltlen", "8",
            "-md", "sha256", "-pbkdf2", "-iter", "200000"]
    if decrypt:
        args.append("-d")
    subprocess.run(args + ["-pass", "env:IPA_EXPORT_PASSWORD", "-in", str(source),
                          "-out", str(destination)], check=True, capture_output=True)


def validate_app(path):
    with zipfile.ZipFile(path) as archive:
        if archive.testzip():
            raise ValueError("Corrupt Simulator archive")
        info = plistlib.loads(archive.read("Payload/Telegram.app/Info.plist"))
        if "iPhoneSimulator" not in info.get("CFBundleSupportedPlatforms", []):
            raise ValueError("Expected an iOS Simulator build")
        if not info.get("CFBundleIdentifier"):
            raise ValueError("Missing application identifier")


def save_app(temp):
    source = temp / "simulator-artifacts/Telegram.ipa"
    validate_app(source)
    manifest = json.loads((temp / "preview-identity.json").read_text())
    manifest["sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    bundle = temp / "preview-app.tar"
    metadata = temp / "preview-app-manifest.json"
    metadata.write_text(json.dumps(manifest))
    try:
        with tarfile.open(bundle, "w") as archive:
            archive.add(source, arcname="Telegram.ipa")
            archive.add(metadata, arcname="manifest.json")
        crypt(bundle, temp / "preview-cache/app.enc")
    finally:
        bundle.unlink(missing_ok=True)
        metadata.unlink(missing_ok=True)


def restore_app(temp):
    encrypted = temp / "preview-cache/app.enc"
    hit = False
    if encrypted.exists():
        bundle = temp / "preview-app.tar"
        try:
            crypt(encrypted, bundle, decrypt=True)
            with tarfile.open(bundle) as archive:
                manifest = json.load(archive.extractfile("manifest.json"))
                expected = json.loads((temp / "preview-identity.json").read_text())
                if any(manifest.get(k) != v for k, v in expected.items()):
                    raise ValueError("Saved application identity does not match")
                destination = temp / "simulator-artifacts/Telegram.ipa"
                destination.parent.mkdir(exist_ok=True)
                with archive.extractfile("Telegram.ipa") as source, destination.open("wb") as output:
                    shutil.copyfileobj(source, output)
                if hashlib.sha256(destination.read_bytes()).hexdigest() != manifest["sha256"]:
                    raise ValueError("Saved application checksum mismatch")
                validate_app(destination)
                hit = True
        except Exception as error:
            print(f"Saved app rejected ({type(error).__name__}); rebuilding", flush=True)
            (temp / "simulator-artifacts/Telegram.ipa").unlink(missing_ok=True)
        finally:
            bundle.unlink(missing_ok=True)
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write(f"hit={'true' if hit else 'false'}\n")
    print("Saved Simulator application: " + ("verified hit" if hit else "miss"), flush=True)


def save_bazel(temp):
    root = temp / "telegram-sim-cache"
    root.mkdir(exist_ok=True)
    # Retain at most 6 GiB, leaving room in GitHub's default quota for app copies.
    files = sorted((p for p in root.rglob("*") if p.is_file()), key=lambda p: p.stat().st_mtime)
    total = sum(p.stat().st_size for p in files)
    for path in files:
        if total <= 6 * 1024 ** 3:
            break
        total -= path.stat().st_size
        path.unlink()
    bundle = temp / "preview-bazel.tar"
    try:
        with tarfile.open(bundle, "w") as archive:
            archive.add(root, arcname="cache")
        crypt(bundle, temp / "preview-cache/bazel.enc")
    finally:
        bundle.unlink(missing_ok=True)
    print(f"Bazel cache retained: {total} bytes", flush=True)


def restore_bazel(temp):
    encrypted = temp / "preview-cache/bazel.enc"
    if not encrypted.exists():
        print("Bazel cache: cold start", flush=True)
        return
    bundle = temp / "preview-bazel.tar"
    root = temp / "telegram-sim-cache"
    try:
        crypt(encrypted, bundle, decrypt=True)
        with tarfile.open(bundle) as archive:
            # Explicit data filter rejects traversal, links outside the destination,
            # device nodes and other unsafe archive members (Python 3.12+).
            archive.extractall(temp / "preview-bazel-unpacked", filter="data")
        shutil.move(str(temp / "preview-bazel-unpacked/cache"), str(root))
        print("Bazel disk cache restored", flush=True)
    except Exception as error:
        print(f"Bazel cache rejected ({type(error).__name__}); cold start", flush=True)
        if root.exists():
            shutil.rmtree(root)
    finally:
        bundle.unlink(missing_ok=True)
        shutil.rmtree(temp / "preview-bazel-unpacked", ignore_errors=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["identity", "restore-app", "save-app", "restore-bazel", "save-bazel"])
    action = parser.parse_args().action
    temp = Path(os.environ["RUNNER_TEMP"])
    (temp / "preview-cache").mkdir(exist_ok=True)
    started = time.monotonic()
    if action == "identity":
        value = identity()
        (temp / "preview-identity.json").write_text(json.dumps(value))
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            output.write(f"base={value['base']}\nsource={value['source']}\n")
    else:
        globals()[action.replace("-", "_")](temp)
    print(f"{action}: {time.monotonic() - started:.1f}s", flush=True)


if __name__ == "__main__":
    main()

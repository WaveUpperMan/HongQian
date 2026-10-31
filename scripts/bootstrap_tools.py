"""Download pinned official tool archives to D:, verifying publisher checksums.

This does not install an IDE, alter PATH, accept SDK manager licenses, or sign in.
Android SDK license text is retained in tools/android. Tools are not redistributed.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import json
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SPECS = [
    ("jadx", "https://github.com/skylot/jadx/releases/download/v1.5.6/jadx-1.5.6.zip",
     "sha256", "545ea2be9c242511bc145755cf4bda2485ade42966e096f8b4d3da2a230e8974", "tools/jadx"),
    ("android-build-tools", "https://dl.google.com/android/repository/build-tools_r36_windows.zip",
     "sha1", "f16ccffd34de8790dede813a6c7d8e2c11a27b50", "tools/android/build-tools"),
    ("android-platform", "https://dl.google.com/android/repository/platform-35_r02.zip",
     "sha1", "0bb560a90a7a2cbd0dd8348224d518b638fe7949", "tools/android/platforms"),
]


def install(spec):
    name, url, algo, expected, destination = spec
    cache = ROOT / "tools/downloads"
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / url.rsplit("/", 1)[1]
    def digest(path):
        h = hashlib.new(algo)
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    if not archive.exists() or digest(archive) != expected:
        partial = archive.with_suffix(".partial")
        with urllib.request.urlopen(url, timeout=60) as r, partial.open("wb") as f:
            for chunk in iter(lambda: r.read(1024 * 1024), b""):
                f.write(chunk)
        if digest(partial) != expected:
            raise RuntimeError(f"Checksum mismatch: {name}")
        partial.replace(archive)
    dest = (ROOT / destination).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for member in z.infolist():
            target = (dest / member.filename).resolve()
            if not target.is_relative_to(dest):
                raise RuntimeError("Archive traversal rejected")
        z.extractall(dest)
    result = {"name": name, "url": url, "algorithm": algo, "checksum": expected,
              "destination": destination}
    print(json.dumps(result), flush=True)
    return result


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(install, SPECS))
    (ROOT / "tools/tool-lock.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

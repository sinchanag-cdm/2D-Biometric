"""scripts/install.py - install everything, and survive a bad download.

    python scripts/install.py          (run it inside the activated venv)

Why this exists: pip stopped with "THESE PACKAGES DO NOT MATCH THE HASHES ... unknown
package". That package is TensorFlow (351 MB). Its download arrived damaged, pip threw it
away, and every new try started again from zero. This script downloads that one big file
in small pieces, continues where it stopped, checks it, and then lets pip do the rest.
"""
import hashlib
import json
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOWNLOADS = ROOT / "data" / "downloads"
PIECE = 4 * 1024 * 1024
OPENCV_OTHERS = ["opencv-python", "opencv-python-headless", "opencv-contrib-python",
                 "opencv-contrib-python-headless"]


def pip(*args, check=True):
    return subprocess.run([sys.executable, "-m", "pip", *args], check=check).returncode


def pinned(name):
    text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    return re.search(rf"^{re.escape(name)}==([\w.]+)", text, re.M).group(1)


def find_wheel(name, version, tag):
    """(url, size, sha256) of the wheel for this Python, from PyPI."""
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=60) as r:
        for f in json.load(r)["urls"]:
            if f["filename"].endswith(tag + ".whl"):
                return f["filename"], f["url"], f["size"], f["digests"]["sha256"]
    raise SystemExit(f"{name} {version} has no download for {tag}. Use 64-bit Python 3.11.")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def download(url, size, digest, dest, tries=3, start=0):
    """Download in pieces, continue after a dropped connection, check the result.
    start: skip this many bytes, to get one file out of a big zip."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    if dest.exists() and dest.stat().st_size == size and sha256(dest) == digest:
        return dest
    for attempt in range(1, tries + 1):
        failures = 0
        while (have := part.stat().st_size if part.exists() else 0) < size:
            end = min(have + PIECE, size) - 1
            try:
                req = urllib.request.Request(url, headers={"Range": f"bytes={start + have}-{start + end}"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    if r.status != 206:
                        raise OSError("server did not send a piece")
                    data = r.read()
                if len(data) != end - have + 1:
                    raise OSError("piece was cut short")
                with open(part, "ab") as f:
                    f.write(data)
                failures = 0
                print(f"\r  {(end + 1) / 1e6:6.0f} of {size / 1e6:.0f} MB", end="", flush=True)
            except OSError as exc:                 # includes URLError and timeouts
                failures += 1
                if failures > 20:
                    raise SystemExit(f"\nThe internet connection keeps failing ({exc}).\n"
                                     "Run this again later: it continues where it stopped.")
                time.sleep(min(2 * failures, 15))
        print("\n  Checking the file ...")
        if part.stat().st_size == size and sha256(part) == digest:
            part.replace(dest)
            return dest
        part.unlink()
        print(f"  The file was damaged on the way (try {attempt} of {tries}). Downloading it again.")
    raise SystemExit(
        "The download is damaged every time. Something on this network or computer is changing\n"
        "it, often a proxy or an antivirus web shield. Try another network, such as a phone\n"
        "hotspot, and run this again.")


def main():
    if sys.version_info[:2] != (3, 11) or sys.maxsize < 2 ** 32:
        raise SystemExit(f"This needs 64-bit Python 3.11. You have {sys.version.split()[0]}.\n"
                         "Make the venv again with:  py -3.11 -m venv venv")
    if sys.prefix == sys.base_prefix:
        raise SystemExit("Turn on the venv first:  venv\\Scripts\\activate")

    print("1/4  Updating pip")
    pip("install", "--upgrade", "pip", check=False)
    if sys.platform.startswith("win"):
        print("2/4  TensorFlow, the big download")
        name, url, size, digest = find_wheel("tensorflow", pinned("tensorflow"), "cp311-cp311-win_amd64")
        wheel = download(url, size, digest, DOWNLOADS / name)
        pip("install", str(wheel))
        wheel.unlink()                             # 351 MB, not needed any more
    print("3/4  Everything else")
    pip("install", "--retries", "10", "--timeout", "60", "-r", str(ROOT / "requirements.txt"))
    # other libraries pull in extra OpenCV copies that clash with ours: keep exactly one
    pip("uninstall", "-y", *OPENCV_OTHERS)
    pip("install", f"opencv-python=={pinned('opencv-python')}", "--no-deps")
    print("4/4  Face models")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "download_models.py")], check=True)
    subprocess.run([sys.executable, "-c", "from face import embed, match_model; embed.warm_up(); match_model.warm_up()"], check=True, cwd=ROOT)
    print("\nAll installed. Start the app with:  python -m ui.main")


if __name__ == "__main__":
    main()

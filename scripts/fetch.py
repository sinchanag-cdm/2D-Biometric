"""scripts/fetch.py - download a big file in pieces, continue after a dropped connection, check it."""
import hashlib
import time
import urllib.request
from pathlib import Path

PIECE = 4 * 1024 * 1024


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

"""Phase 6: CPU timing evaluation for FaceVault stages.

Measures cold-start and warm-run timings (in ms) using time.perf_counter()
on temporary files and keys only (never touches data/ or data/device.key).

Usage:
    python eval/run_timing.py                # stub mode, 10 warm runs
    python eval/run_timing.py --runs 5       # stub mode, 5 warm runs
    python eval/run_timing.py --real         # real MediaPipe + FaceNet + BCH + webcam liveness
"""
import argparse
import csv
import ctypes
import hashlib
import os
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np

from crypto.file_lock import lock_file, unlock_file
from otp.otp import generate_secret, hotp, totp, verify_hotp, verify_totp_step

FILE_SIZES = (
    ("100 KB", 100 * 1024),
    ("5 MB", 5 * 1024 * 1024),
    ("50 MB", 50 * 1024 * 1024),
)


def _total_ram_gb() -> str:
    if os.name == "nt":
        class _MemStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        st = _MemStatus()
        st.dwLength = ctypes.sizeof(_MemStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return f"{st.ullTotalPhys / (1024 ** 3):.1f} GB"
    return "Unknown"


def machine_info() -> Dict[str, str]:
    """Return non-identifying hardware/runtime details for the report header."""
    cpu = platform.processor() or platform.machine() or "Unknown CPU"
    cores = os.cpu_count() or 1
    return {
        "OS": f"{platform.system()} {platform.release()}",
        "CPU": f"{cpu} ({cores} logical cores)",
        "RAM": _total_ram_gb(),
        "Python": platform.python_version(),
    }


def _time_stage(name: str, fn: Callable[[], object], runs: int, note: str = "") -> Dict:
    t0 = time.perf_counter()
    fn()
    cold_ms = (time.perf_counter() - t0) * 1000.0

    warm: List[float] = []
    for _ in range(runs):
        t1 = time.perf_counter()
        fn()
        warm.append((time.perf_counter() - t1) * 1000.0)

    return {
        "stage": name,
        "note": note,
        "cold_ms": round(cold_ms, 2),
        "warm_runs": runs,
        "mean_ms": round(statistics.mean(warm), 2),
        "median_ms": round(statistics.median(warm), 2),
        "min_ms": round(min(warm), 2),
        "max_ms": round(max(warm), 2),
        "stdev_ms": round(statistics.stdev(warm), 2) if len(warm) >= 2 else 0.0,
    }


def run_benchmark(runs: int = 10, real: bool = False) -> List[Dict]:
    if runs < 1:
        raise ValueError("--runs must be >= 1")

    rows: List[Dict] = []

    with tempfile.TemporaryDirectory() as tmp_str:
        tmp = Path(tmp_str)
        temp_key = os.urandom(32)
        temp_dev_key = os.urandom(32)

        if real:
            from app.face_backend import CameraSession
            from face import detect, embed, face_key, fuzzy

            frame = np.random.randint(80, 180, (480, 640, 3), dtype=np.uint8)
            fake_lm = np.full((478, 3), 0.5, dtype=np.float32)
            fake_lm[33, :2] = [0.42, 0.45]
            fake_lm[133, :2] = [0.46, 0.45]
            fake_lm[362, :2] = [0.54, 0.45]
            fake_lm[263, :2] = [0.58, 0.45]
            crops_7 = [np.random.randint(60, 200, (160, 160, 3), dtype=np.uint8) for _ in range(7)]

            rows.append(_time_stage(
                "Face detection",
                lambda: (detect._detect_all(frame), detect.aligned_crop(frame, fake_lm)),
                runs,
                note="MediaPipe + aligned crop",
            ))

            embs_box = {}

            def _do_embed():
                embs_box["v"] = embed.embed_crops(crops_7)

            rows.append(_time_stage("Embedding generation", _do_embed, runs, note="FaceNet (7 crops)"))

            embs = embs_box["v"]
            _, helper_json, salt = face_key.enroll_key(embs, device_key=temp_dev_key)
            import json
            helper_obj = json.loads(helper_json)
            fuzzy_bytes = helper_obj["fuzzy"].encode()

            # Force template fallback by passing only template fields
            tpl_only = json.dumps({
                "v": 1,
                "template": helper_obj["template"],
                "wrapped_match": helper_obj["wrapped_match"],
            }).encode()

            rows.append(_time_stage(
                "Matching (cosine fallback)",
                lambda: face_key.reproduce_key(embs, tpl_only, salt, device_key=temp_dev_key),
                runs,
                note="Template decrypt + cosine",
            ))
            rows.append(_time_stage(
                "Key reconstruction (fuzzy)",
                lambda: fuzzy.reproduce_embeddings(embs, fuzzy_bytes),
                runs,
                note="BCH(127,15) + HKDF",
            ))

            def _live_once():
                sess = CameraSession(timeout=15.0)
                try:
                    sess.liveness_check()
                finally:
                    sess.close()

            rows.append(_time_stage("Liveness (user-dependent)", _live_once, 1, note="Interactive webcam"))
        else:
            from liveness.liveness import LivenessChallenge

            stub_salt = os.urandom(16)
            stub_emb = [0.1] * 128
            stored_vec = np.asarray(stub_emb, dtype=np.float64)
            stored_norm = stored_vec / np.linalg.norm(stored_vec)
            stub_lm = np.full((478, 3), 0.5, dtype=np.float32)

            rows.append(_time_stage(
                "Face detection (stub)",
                lambda: np.mean(np.zeros((160, 160, 3), dtype=np.uint8)),
                runs,
                note="Simulated stub",
            ))
            rows.append(_time_stage(
                "Embedding generation (stub)",
                lambda: [0.1] * 128,
                runs,
                note="Simulated stub",
            ))
            rows.append(_time_stage(
                "Matching (stub)",
                lambda: float(np.dot(stored_norm, stored_norm)) >= 0.70,
                runs,
                note="Cosine check",
            ))
            rows.append(_time_stage(
                "Key reconstruction (stub)",
                lambda: hashlib.sha256(stub_salt + str(stub_emb).encode()).digest(),
                runs,
                note="SHA-256 stub",
            ))

            ch = LivenessChallenge(("blink", "turn_left"))
            rows.append(_time_stage(
                "Liveness (user-dependent, stub)",
                lambda: ch.update(stub_lm, (480, 640, 3)),
                runs,
                note="Single frame update",
            ))

        # Real AES-256-GCM File Lock & Unlock across 100 KB, 5 MB, 50 MB
        for label, size_bytes in FILE_SIZES:
            src = tmp / f"sample_{size_bytes}.bin"
            src.write_bytes(os.urandom(size_bytes))
            locked_path = src.with_name(src.name + ".locked")
            out_path = tmp / f"unlocked_{size_bytes}.bin"

            def _do_lock(s=src, lp=locked_path):
                if lp.exists():
                    lp.unlink()
                lock_file(s, temp_key)

            def _do_unlock(lp=locked_path, op=out_path):
                if op.exists():
                    op.unlink()
                unlock_file(lp, temp_key, op)

            rows.append(_time_stage(f"File lock ({label})", _do_lock, runs, note="AES-256-GCM + verify"))
            rows.append(_time_stage(f"File unlock ({label})", _do_unlock, runs, note="AES-256-GCM"))

        # Real HOTP / TOTP generation and verification
        secret = generate_secret()
        hotp_code = hotp(secret, 1)
        totp_now = 1_700_000_000.0
        totp_code = totp(secret, for_time=totp_now)

        rows.append(_time_stage("HOTP generate", lambda: hotp(secret, 1), runs, note="HMAC-SHA1"))
        rows.append(_time_stage("HOTP verify", lambda: verify_hotp(secret, hotp_code, 0), runs, note="Window=3"))
        rows.append(_time_stage("TOTP generate", lambda: totp(secret, for_time=totp_now), runs, note="HMAC-SHA1"))
        rows.append(_time_stage("TOTP verify", lambda: verify_totp_step(secret, totp_code, for_time=totp_now), runs, note="Window=1"))

    return rows


def format_markdown(rows: List[Dict], info: Dict[str, str], mode_label: str) -> str:
    lines = [
        "# FaceVault Timing Evaluation",
        "",
        f"- **Mode:** {mode_label}",
        f"- **OS:** {info['OS']}",
        f"- **CPU:** {info['CPU']}",
        f"- **RAM:** {info['RAM']}",
        f"- **Python:** {info['Python']}",
        "",
        "| Stage | Cold (ms) | Warm Mean (ms) | Median (ms) | Min (ms) | Max (ms) | StdDev (ms) | Notes |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['stage']} | {r['cold_ms']:.2f} | {r['mean_ms']:.2f} | "
            f"{r['median_ms']:.2f} | {r['min_ms']:.2f} | {r['max_ms']:.2f} | "
            f"{r['stdev_ms']:.2f} | {r['note']} |"
        )
    lines.append("")
    return "\n".join(lines)


def print_table(rows: List[Dict], info: Dict[str, str], mode_label: str) -> None:
    print(f"FaceVault Timing Evaluation ({mode_label})")
    print(f"OS: {info['OS']} | CPU: {info['CPU']} | RAM: {info['RAM']} | Python: {info['Python']}")
    print("-" * 108)
    print(f"{'Stage':<32} {'Cold':>9} {'Mean':>9} {'Median':>9} {'Min':>9} {'Max':>9} {'StdDev':>9}  Notes")
    print("-" * 108)
    for r in rows:
        print(
            f"{r['stage']:<32} {r['cold_ms']:>9.2f} {r['mean_ms']:>9.2f} "
            f"{r['median_ms']:>9.2f} {r['min_ms']:>9.2f} {r['max_ms']:>9.2f} "
            f"{r['stdev_ms']:>9.2f}  {r['note']}"
        )
    print("-" * 108)


def save_results(rows: List[Dict], info: Dict[str, str], mode_label: str, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "timing.csv"
    md_path = out_dir / "timing.md"

    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        fh.write(f"# Mode: {mode_label} | OS: {info['OS']} | CPU: {info['CPU']} | RAM: {info['RAM']} | Python: {info['Python']}\n")
        writer = csv.DictWriter(
            fh,
            fieldnames=["stage", "cold_ms", "warm_runs", "mean_ms", "median_ms", "min_ms", "max_ms", "stdev_ms", "note"],
        )
        writer.writeheader()
        writer.writerows(rows)

    md_path.write_text(format_markdown(rows, info, mode_label), encoding="utf-8")
    return csv_path, md_path


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="FaceVault CPU timing benchmark")
    parser.add_argument("--runs", type=int, default=10, help="number of warm runs per stage (default: 10)")
    parser.add_argument("--real", action="store_true", help="benchmark real MediaPipe + FaceNet + BCH + webcam liveness")
    parser.add_argument("--out-dir", default=str(ROOT / "eval" / "results"), help="directory for timing.csv and timing.md")
    args = parser.parse_args(argv)

    mode_label = "Real Webcam + ML Pipeline" if args.real else "Stub Mode (with real crypto & OTP)"
    info = machine_info()
    rows = run_benchmark(runs=args.runs, real=args.real)
    print_table(rows, info, mode_label)
    csv_path, md_path = save_results(rows, info, mode_label, Path(args.out_dir))
    print(f"Saved CSV: {csv_path}")
    print(f"Saved Markdown: {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

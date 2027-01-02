"""AES-256-GCM folder locking and unlocking.

Packs a folder into a single encrypted `<name>.folder.locked` file in memory
(never writes an unencrypted archive to disk), verifies round-trip decryption
and every path/SHA-256 hash, and re-checks the live folder against the manifest
right before removing the original.
"""
import hashlib
import io
import os
import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Tuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from crypto.file_lock import WrongKeyError

FOLDER_MAGIC = b"FKD1"
FOLDER_SUFFIX = ".folder.locked"
MAX_FOLDER_BYTES = 100 * 1024 * 1024  # 100 MB uncompressed limit
_PROJECT_ROOT = Path(__file__).resolve().parent.parent


class UnsafeFolderError(ValueError):
    """Raised when a folder or archive entry violates safety rules."""


def _is_reparse_or_symlink(path: Path) -> bool:
    """Detect POSIX symlinks and Windows symlinks/junctions without following them."""
    if os.path.islink(path):
        return True
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    return bool(attrs & reparse_flag)


def _forbidden_roots() -> List[Path]:
    """System, user-home, and FaceVault directories that must never be locked."""
    roots: List[Path] = [Path.home().resolve(), _PROJECT_ROOT.resolve()]
    for env_var in ("SystemRoot", "WINDIR", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        val = os.environ.get(env_var)
        if val:
            roots.append(Path(val).resolve())
    return roots


def validate_folder_for_lock(folder_path) -> Tuple[Path, Dict]:
    """Validate folder safety, reject symlinks/junctions, check size limit, and build manifest."""
    raw = Path(folder_path)
    if not raw.exists():
        raise FileNotFoundError(f"Folder not found: {raw}")
    if _is_reparse_or_symlink(raw):
        raise UnsafeFolderError("Symlinks and junctions are not allowed when locking a folder.")
    if not raw.is_dir():
        raise NotADirectoryError(f"Not a folder: {raw}")

    resolved = raw.resolve()
    if resolved == resolved.parent:
        raise UnsafeFolderError("Cannot lock a drive root.")

    data_dir = (_PROJECT_ROOT / "data").resolve()
    if data_dir == resolved or data_dir in resolved.parents or resolved in data_dir.parents:
        raise UnsafeFolderError("Cannot lock the FaceVault project folder or any folder containing its data folder.")

    for bad in _forbidden_roots():
        if resolved == bad or resolved in bad.parents:
            raise UnsafeFolderError(f"Refusing to lock protected system or user folder: {resolved}")

    dirs: List[str] = []
    files: Dict[str, Tuple[int, bytes]] = {}
    total_bytes = 0

    for root, dirnames, filenames in os.walk(raw, topdown=True, followlinks=False):
        root_p = Path(root)
        for dname in sorted(dirnames):
            dp = root_p / dname
            if _is_reparse_or_symlink(dp):
                raise UnsafeFolderError(f"Symlink or junction found inside folder: {dp.name}")
            rel_dir = dp.relative_to(raw).as_posix()
            dirs.append(rel_dir)

        for fname in sorted(filenames):
            fp = root_p / fname
            if _is_reparse_or_symlink(fp):
                raise UnsafeFolderError(f"Symlink or junction found inside folder: {fp.name}")
            st = os.lstat(fp)
            if not stat.S_ISREG(st.st_mode):
                raise UnsafeFolderError(f"Unsupported non-regular file inside folder: {fp.name}")
            total_bytes += st.st_size
            if total_bytes > MAX_FOLDER_BYTES:
                limit_mb = MAX_FOLDER_BYTES // (1024 * 1024)
                raise UnsafeFolderError(
                    f"Folder exceeds the {limit_mb} MB maximum size limit and was NOT locked."
                )
            data = fp.read_bytes()
            if len(data) != st.st_size:
                raise OSError(f"File changed while reading: {fp.name}")
            rel_file = fp.relative_to(raw).as_posix()
            files[rel_file] = (len(data), hashlib.sha256(data).digest())

    manifest = {"dirs": sorted(dirs), "files": files, "total_bytes": total_bytes}
    return raw, manifest


def verify_folder_matches_manifest(folder_path: Path, manifest: Dict) -> None:
    """Re-walk folder just before deletion to ensure nothing was added, removed, or modified."""
    cur_dirs: List[str] = []
    cur_files: Dict[str, Tuple[int, bytes]] = {}
    for root, dirnames, filenames in os.walk(folder_path, topdown=True, followlinks=False):
        root_p = Path(root)
        for dname in sorted(dirnames):
            dp = root_p / dname
            if _is_reparse_or_symlink(dp):
                raise UnsafeFolderError(f"Symlink or junction appeared during locking: {dp.name}")
            cur_dirs.append(dp.relative_to(folder_path).as_posix())
        for fname in sorted(filenames):
            fp = root_p / fname
            if _is_reparse_or_symlink(fp):
                raise UnsafeFolderError(f"Symlink or junction appeared during locking: {fp.name}")
            data = fp.read_bytes()
            cur_files[fp.relative_to(folder_path).as_posix()] = (len(data), hashlib.sha256(data).digest())

    if sorted(cur_dirs) != manifest["dirs"] or cur_files != manifest["files"]:
        raise RuntimeError(
            "Folder contents changed while locking; original folder was kept untouched."
        )


def _safe_rel_posix(member_name: str) -> str:
    """Validate an archive member path, rejecting absolute paths, drive letters, and '..'."""
    norm = member_name.replace("\\", "/").rstrip("/")
    if not norm:
        raise UnsafeFolderError("Unsafe empty path in archive.")
    if norm.startswith("/") or (len(norm) >= 2 and norm[1] == ":"):
        raise UnsafeFolderError(f"Unsafe absolute path in archive: {member_name}")
    pure = PurePosixPath(norm)
    if ".." in pure.parts or pure.is_absolute():
        raise UnsafeFolderError(f"Unsafe path traversal in archive: {member_name}")
    clean = "/".join(p for p in pure.parts if p and p != ".")
    if not clean:
        raise UnsafeFolderError(f"Unsafe path in archive: {member_name}")
    return clean


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0o170000
    return mode == stat.S_IFLNK


def _pack_folder_to_zip_bytes(folder_path: Path, manifest: Dict) -> bytes:
    """Pack validated folder into an in-memory ZIP archive (no unencrypted file on disk)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_dir in manifest["dirs"]:
            zi = zipfile.ZipInfo(rel_dir.rstrip("/") + "/")
            zf.writestr(zi, b"")
        for rel_file, (expected_size, expected_hash) in manifest["files"].items():
            fp = folder_path / Path(*rel_file.split("/"))
            data = fp.read_bytes()
            if len(data) != expected_size or hashlib.sha256(data).digest() != expected_hash:
                raise RuntimeError(f"File changed while packing: {rel_file}")
            zf.writestr(rel_file, data)
    return buf.getvalue()


def _verify_zip_bytes_against_manifest(zip_bytes: bytes, manifest: Dict) -> None:
    """Verify decrypted ZIP integrity, safe paths, directories, and every file's SHA-256 hash."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"Corrupted archive entry: {bad}")
        seen_dirs = set()
        seen_files: Dict[str, Tuple[int, bytes]] = {}
        for info in zf.infolist():
            if _is_zip_symlink(info):
                raise UnsafeFolderError(f"Unsafe symlink entry in archive: {info.filename}")
            clean = _safe_rel_posix(info.filename)
            if info.is_dir():
                seen_dirs.add(clean)
            else:
                data = zf.read(info.filename)
                seen_files[clean] = (len(data), hashlib.sha256(data).digest())
        if sorted(seen_dirs) != manifest["dirs"] or seen_files != manifest["files"]:
            raise ValueError("Encrypted folder verification failed: contents mismatch.")


def lock_folder_archive(
    folder_path,
    key: bytes,
    out_dir: Optional[str] = None,
    manifest: Optional[Dict] = None,
) -> Tuple[Path, bytes, Dict]:
    """Encrypt a folder into `<name>.folder.locked` and verify round-trip decryption.

    Leaves the original folder untouched so callers can record in DB and re-check
    the manifest right before removing the original.
    """
    if len(key) != 32:
        raise ValueError("Key must be exactly 32 bytes (AES-256)")
    src, checked_manifest = validate_folder_for_lock(folder_path)
    use_manifest = manifest if manifest is not None else checked_manifest

    zip_bytes = _pack_folder_to_zip_bytes(src, use_manifest)
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, zip_bytes, FOLDER_MAGIC)

    out_parent = Path(out_dir) if out_dir else src.parent
    out = out_parent / (src.name + FOLDER_SUFFIX)
    if out.exists():
        raise FileExistsError(f"Locked archive already exists: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)

    tmp = out.with_name(out.name + ".tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(FOLDER_MAGIC + nonce + ciphertext)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, out)
    except Exception:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise

    try:
        blob = out.read_bytes()
        if blob[:4] != FOLDER_MAGIC:
            raise ValueError("Locked folder verification failed: bad header")
        decrypted_zip = AESGCM(key).decrypt(blob[4:16], blob[16:], FOLDER_MAGIC)
        _verify_zip_bytes_against_manifest(decrypted_zip, use_manifest)
    except Exception:
        out.unlink(missing_ok=True)
        raise

    return out, nonce, use_manifest


def free_folder_path(path: Path) -> Path:
    """Never overwrite an existing folder or file; append (unlocked) if needed."""
    if not path.exists():
        return path
    n = 1
    while True:
        tag = "(unlocked)" if n == 1 else f"(unlocked {n})"
        candidate = path.with_name(f"{path.name} {tag}")
        if not candidate.exists():
            return candidate
        n += 1


def unlock_folder_archive(locked_path, key: bytes, out_dir: Optional[str] = None, keep_locked: bool = False) -> Path:
    """Decrypt `<name>.folder.locked`, extract to a staging folder, verify, and move into place.

    Deletes `.folder.locked` only after the restored folder is verified and moved, or never
    with keep_locked.
    """
    if len(key) != 32:
        raise ValueError("Key must be exactly 32 bytes (AES-256)")
    lp = Path(locked_path)
    if not lp.is_file():
        raise FileNotFoundError(f"Locked folder not found: {lp}")

    blob = lp.read_bytes()
    if blob[:4] != FOLDER_MAGIC:
        raise ValueError("Not a locked folder archive")
    nonce, ciphertext = blob[4:16], blob[16:]
    try:
        zip_bytes = AESGCM(key).decrypt(nonce, ciphertext, FOLDER_MAGIC)
    except InvalidTag:
        raise WrongKeyError("Wrong key or locked folder was tampered with")

    base_name = lp.name[:-len(FOLDER_SUFFIX)] if lp.name.endswith(FOLDER_SUFFIX) else lp.stem
    dest_parent = Path(out_dir) if out_dir else lp.parent
    dest_parent.mkdir(parents=True, exist_ok=True)
    final_dir = free_folder_path(dest_parent / base_name)
    staging = dest_parent / f".{base_name}.unlocking.{os.getpid()}"
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)

    try:
        staging.mkdir(parents=True, exist_ok=False)
        expected_dirs: List[str] = []
        expected_files: Dict[str, Tuple[int, bytes]] = {}
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                raise ValueError(f"Corrupted archive entry: {bad}")
            for info in zf.infolist():
                if _is_zip_symlink(info):
                    raise UnsafeFolderError(f"Unsafe symlink entry in archive: {info.filename}")
                clean = _safe_rel_posix(info.filename)
                target = staging / Path(*clean.split("/"))
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    expected_dirs.append(clean)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    data = zf.read(info.filename)
                    target.write_bytes(data)
                    expected_files[clean] = (len(data), hashlib.sha256(data).digest())

        verify_folder_matches_manifest(
            staging,
            {"dirs": sorted(expected_dirs), "files": expected_files, "total_bytes": 0},
        )
        os.replace(staging, final_dir)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    if not keep_locked:
        lp.unlink(missing_ok=True)
    return final_dir

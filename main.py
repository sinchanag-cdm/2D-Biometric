"""
main.py

Command-line entry point, usable until Member 2's UI (ui/app.py) is ready.
The UI will create a Vault the same way, with build_vault().

    python main.py setup   <folder> [--no-face]
    python main.py unlock  <folder> [--method face|password|recovery_code|temp_passkey]
    python main.py lock    <folder> [--method ...]
    python main.py status  <folder>
    python main.py passkey <folder> [--days 7] [--method ...]
    python main.py passwd  <folder> [--method ...]
    python main.py reenrol <folder> [--method ...]
    python main.py remove  <folder> [--method ...]

Add --stubs to force the fake face/liveness modules (for testing).
Secrets are always typed at a hidden prompt, never on the command line.
"""

import argparse
import getpass
import sys

from vault import Vault, VaultError, METHODS


def build_vault(force_stubs: bool = False, db_path: str = None) -> Vault:
    """
    Wire in the real modules if they exist, otherwise the stubs.
    PHASE 5: when teammates' code lands, only this function changes.
    """
    face_module = liveness = capture = None
    used_stubs = []

    if not force_stubs:
        try:
            from face import fuzzy as face_module           # Member 3: enrol / reproduce
        except ImportError:
            face_module = None
        try:
            from liveness.challenges import run_challenge as liveness   # Member 4
        except ImportError:
            liveness = None
        try:
            from face.camera import capture_frames as capture         # Member 3
        except ImportError:
            capture = None

    # Only use a teammate's module if it already matches docs/interfaces.md;
    # a module with a different API would crash the vault at runtime.
    if face_module is not None and not all(hasattr(face_module, n) for n in ("enrol", "reproduce")):
        face_module = None
    if face_module is None or capture is None:
        from auth.stubs import StubFaceModule, fake_capture_frames
        face_module, capture = StubFaceModule(), fake_capture_frames
        used_stubs.append("face")
    if liveness is None:
        liveness = lambda: True
        used_stubs.append("liveness")

    store = None
    try:
        from storage.db import Database as Store            # Member 2
        if all(hasattr(Store, n) for n in ("save_record", "load_record",
                                           "delete_record", "counter_store")):
            store = Store(db_path) if db_path else Store()
    except ImportError:
        pass
    if store is None:
        from storage.json_store import JsonStore
        store = JsonStore()

    on_attempt = None
    try:
        if db_path and hasattr(store, "_conn"):
            from storage.logs import Logger
            on_attempt = Logger(store).log_attempt
        else:
            from storage.logs import log_attempt as on_attempt  # Member 2
        if not callable(on_attempt):
            on_attempt = None
    except ImportError:
        pass

    if used_stubs:
        print(f"[warning] using STUB {' and '.join(used_stubs)} module(s): NOT secure, for testing only",
              file=sys.stderr)
    return Vault(store=store, face_module=face_module, liveness_check=liveness,
                 capture_frames=capture, on_attempt=on_attempt)


# ---- prompts ---------------------------------------------------------------

def read_secret(prompt: str) -> str:
    """Hidden prompt in a terminal. When input is piped (scripts, automated
    tests) there is no terminal to hide typing in, so read a line instead."""
    if sys.stdin is not None and sys.stdin.isatty():
        return getpass.getpass(prompt)
    print(prompt, end="", flush=True)
    line = sys.stdin.readline() if sys.stdin is not None else ""
    if not line:
        raise VaultError("no input")
    print()
    return line.rstrip("\r\n")


def ask_secret(method: str) -> str:
    if method == "face":
        return None
    label = {"password": "Password", "recovery_code": "Recovery code",
             "temp_passkey": "Temporary passkey"}[method]
    return read_secret(f"{label}: ")


def ask_new_password(allow_empty: bool) -> str:
    while True:
        pw = read_secret("New password" + (" (Enter to skip)" if allow_empty else "") + ": ")
        if not pw and allow_empty:
            return None
        if len(pw) < 8:
            print("Use at least 8 characters.")
            continue
        if read_secret("Repeat it: ") != pw:
            print("They did not match.")
            continue
        return pw


def show_once(title: str, value: str) -> None:
    print("\n" + "=" * 50)
    print(title)
    print(f"    {value}")
    print("Write it down now. It will NOT be shown again.")
    print("=" * 50 + "\n")


def authenticate(vault: Vault, folder: str, method: str, open_files: bool) -> bool:
    if method == "face":
        print("Look at the camera and follow the prompts...")
    fn = vault.unlock if open_files else vault.authenticate
    result = fn(folder, method, ask_secret(method))
    if not result.success:
        msg = f"Failed: {result.reason}"
        if result.retry_after:
            msg += f" (wait {int(result.retry_after) + 1} s)"
        print(msg)
        return False
    if result.new_recovery_code:
        show_once("Your recovery code was used, so here is a NEW one:", result.new_recovery_code)
    return True


# ---- commands --------------------------------------------------------------

def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="secure-locker", description="Face-unlocked folder locker")
    p.add_argument("command", choices=["setup", "unlock", "lock", "status",
                                       "passkey", "passwd", "reenrol", "remove"])
    p.add_argument("folder")
    p.add_argument("--method", choices=METHODS, default="face")
    p.add_argument("--no-face", action="store_true", help="setup with a password only")
    p.add_argument("--days", type=float, default=7, help="temporary passkey lifetime")
    p.add_argument("--stubs", action="store_true", help="force fake face/liveness modules")
    p.add_argument("--db", default=None, help="path to SQLite database (defaults to data/app.db)")
    args = p.parse_args(argv)

    vault = build_vault(force_stubs=args.stubs, db_path=args.db)
    folder = args.folder
    try:
        if args.command == "status":
            print(vault.status(folder))
            if vault.is_protected(folder):
                print("unlock methods:", ", ".join(vault.methods_available(folder)))
            return 0

        if args.command == "setup":
            use_face = not args.no_face
            if use_face:
                print("Enrolling your face. Look at the camera...")
            password = ask_new_password(allow_empty=use_face)
            result = vault.setup(folder, password=password, use_face=use_face)
            show_once("Your RECOVERY CODE:", result.recovery_code)
            print(f"Locked: {result.locked_path}")
            return 0

        if args.command == "unlock":
            if not authenticate(vault, folder, args.method, open_files=True):
                return 1
            print(f"Unlocked: {vault.status(folder)}")
            return 0

        # every other command needs the master key in memory first
        if args.command == "lock" and vault.status(folder) == "locked":
            print("Already locked.")
            return 0
        if not authenticate(vault, folder, args.method, open_files=False):
            return 1

        if args.command == "lock":
            print(f"Locked: {vault.lock(folder)}")
        elif args.command == "passkey":
            passkey = vault.make_temp_passkey(folder, int(args.days * 24 * 3600))
            show_once(f"TEMPORARY PASSKEY (works once, for {args.days:g} days):", passkey)
        elif args.command == "passwd":
            vault.change_password(folder, ask_new_password(allow_empty=True))
            print("Password updated.")
        elif args.command == "reenrol":
            print("Look at the camera...")
            vault.reenrol_face(folder)
            print("Face enrolled again.")
        elif args.command == "remove":
            vault.remove_protection(folder)
            print("Protection removed; the folder is a normal folder again.")
        return 0

    except VaultError as e:
        print(f"Error: {e}")
        return 1
    finally:
        vault.close()


if __name__ == "__main__":
    sys.exit(main())

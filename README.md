# FaceVault – 2D Biometric Authentication System

Passwordless facial-biometric authentication and AES-256-GCM file locking for Windows (CPU-only).

## Install on any Windows laptop (one click)

1. On GitHub, click **Code > Download ZIP**, then right-click the zip and choose **Extract All**.
2. Open the `installer` folder and double-click **Install FaceVault**.
   If Windows shows a warning, click **More info**, then **Run anyway**.
3. When it says **Done**, FaceVault opens in the browser. Next time, use the desktop icon.
4. Double-click **Set admin PIN** in the same folder to choose the PIN of the admin page.

Python is not needed. It needs internet once and about 3 GB free. Each laptop keeps its own
accounts in `%LOCALAPPDATA%\FaceVault\app\data`; do not delete that folder while files are locked.

Every face check asks for a head turn and a blink or open mouth, in random order. This is made to
refuse photos. It cannot stop a video of the right movements in the right order, or a good 3D mask.
The same-person model (InsightFace w600k_r50) is for non-commercial research use only.

## Developer setup (Windows)

- **Python:** Python 3.13 (tested on `3.13.9`, 64-bit)
- **Internet:** Required on the first run to install packages, download the MediaPipe face landmarker model, and download FaceNet weights (~90 MB) on first real-webcam use.

1. **Create and activate a virtual environment (PowerShell):**
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```
   If PowerShell blocks script execution, run:
   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
   ```

2. **Install dependencies:**
   ```powershell
   .\venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. **Download the MediaPipe face landmarker model:**
   ```powershell
   .\venv\Scripts\python.exe scripts/download_models.py
   ```

4. **Set the admin PIN** (for the admin page with the activity of all accounts): double-click `installer/Set admin PIN.bat`
   if you used the installer, or create a `.env` file in this folder (never commit it) with:
   ```env
   FACEVAULT_ADMIN_PIN=your-admin-pin-here
   ```

5. **Run the Streamlit app:**
   ```powershell
   .\venv\Scripts\python.exe -m streamlit run ui/app.py
   ```
   Open the local URL printed in the terminal (usually `http://localhost:8501`).

6. **Run the test suite:**
   ```powershell
   .\venv\Scripts\python.exe -m pytest -q
   ```

## How it works, in short

| Part | Where |
|---|---|
| One account per name (capitals don't matter) and per face | `storage/db.py`, `app/workflow.py` |
| The key: random, unwrapped by face (BCH fuzzy extractor or template match) or password | `face/face_key.py`, `face/fuzzy.py`, `crypto/` |
| Face model and light correction | `face/match_model.py`, `face/detect.py` |
| Files open in a pop-up or in their program, and lock again, also after a crash | `app/open_items.py`, `app/auto_lock.py` |
| Logins with a random ticket per browser tab | `app/sessions.py` |
| Admin page | `app/admin.py`, `ui/admin_screen.py` |
| Accuracy, FAR, FRR, EER | `eval/run_face_trials.py`, `eval/results/RESULTS.md` |

The face model (InsightFace w600k_r50) is licensed for **non-commercial research** only.

---

## Secure Locker CLI (Legacy / Folder Lock)

Lock a folder with AES-256-GCM encryption and unlock it with your face (plus
a liveness check), a password, a one-time recovery code, or a temporary
passkey for when an injury stops face unlock from working.

## Quick start

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt

.\venv\Scripts\python.exe main.py setup  C:\path\to\MyFolder
.\venv\Scripts\python.exe main.py status C:\path\to\MyFolder
.\venv\Scripts\python.exe main.py unlock C:\path\to\MyFolder                     # face
.\venv\Scripts\python.exe main.py unlock C:\path\to\MyFolder --method password
.\venv\Scripts\python.exe main.py lock   C:\path\to\MyFolder
```

Or use the packaged build (see *Packaging*): `secure-locker.exe setup C:\path\to\MyFolder`.

| Command | What it does |
|---|---|
| `setup <folder> [--no-face]` | Enrol face and/or a password, show the recovery code once, lock the folder |
| `unlock <folder> [--method M]` | `M` = `face` (default), `password`, `recovery_code`, `temp_passkey` |
| `lock <folder> [--method M]` | Lock it again (asks you to prove who you are first) |
| `status <folder>` | `locked`, `unlocked`, `interrupted`, `missing` or `not protected` |
| `passkey <folder> [--days 7]` | Make a one-use temporary passkey (injury cases) |
| `passwd <folder>` | Set, change or remove the password |
| `reenrol <folder>` | Scan your face again |
| `remove <folder>` | Stop protecting the folder (it must be unlocked) |
| `--stubs` | Force the fake face/liveness modules (testing only) |

> Until the face and liveness modules are merged, the app uses **stubs** and
> prints `[warning] using STUB ... NOT secure`. Do not protect real data then.

## How it works

```
                  ┌─────────────── one random 256-bit MASTER KEY per folder ───────────────┐
                  │                                                                        │
  folder ──zip──► AES-256-GCM ──► Folder.locked              stored in the vault record:   │
                                                              wrapped with face key   ◄────┤
  Unlock by face:                                             wrapped with password   ◄────┤ (scrypt)
   1. liveness  (Member 4: blink / turn / mouth challenge)    wrapped with recovery   ◄────┤ (scrypt)
   2. identity  (Member 3: fuzzy extractor -> face key)       wrapped with temp key   ◄────┘ (scrypt + expiry)
   3. key       (unwrap master key; AES-GCM proves it is right)
```

- **The master key is never stored.** Only wrapped (encrypted) copies are,
  one per unlock method. Any one method unwraps the same master key.
- **Wrapping:** `HKDF-SHA256(secret)` → AES-256-GCM over the master key.
  Typed secrets go through **scrypt** (N=2¹⁴, r=8, p=1) with a random salt first.
- **Tamper detection:** AES-GCM rejects a wrong key or any changed byte.
- **Lockout:** 5 failures in a row (any method) lock every method for 5 min,
  doubling each time, up to 24 h. Counters are saved, so restarting the app
  does not reset them. Camera errors are not counted.
- **Recovery code:** 20 characters (about 99 bits), shown once. After it is
  used, a new one is issued.
- **Temporary passkey:** expires at a set time and is deleted after one use.
  The expiry is mixed into its key, so editing it in the store does not help.
- **Crash safety:** when locking, the original is deleted only after the
  `.locked` file is written, synced and decrypted back successfully. When
  unlocking, the `.locked` file is deleted last.

### Limitations

- The whole folder is held in memory while locking, so very large folders
  (several GB) are not suitable.
- Deleted originals are removed normally, not securely overwritten; on an
  SSD the old data may be recoverable with forensic tools.
- Passkey expiry trusts the computer's clock.
- The vault record lives in `%USERPROFILE%\.secure_locker\vault_data.json`.
  If it is lost, locked folders cannot be opened. Back it up.

## Project layout

| Path | Owner | Contents |
|---|---|---|
| `core/crypto.py` | Member 1 | AES-256-GCM, HKDF, scrypt |
| `core/keys.py` | Member 1 | master key, `wrap_key` / `unwrap_key` |
| `core/recovery.py` | Member 1 | recovery code, temporary passkey |
| `locker/folder_lock.py` | Member 1 | crash-safe folder lock / unlock |
| `auth/controller.py` | Member 1 | liveness → identity → key, lockout |
| `auth/stubs.py` | Member 1 | stand-ins for the face and liveness modules |
| `vault.py` | Member 1 | joins everything; the only thing the UI calls |
| `main.py` | Member 1 | command line, `build_vault()` plugs the modules in |
| `storage/json_store.py` | Member 1 | stand-in for Member 2's `storage/db.py` |
| `storage/db.py`, `storage/logs.py`, `otp/`, `ui/` | Member 2 | |
| `face/` | Member 3 | |
| `liveness/` | Member 4 | |
| `docs/interfaces.md` | all | agreed function names and data formats |
| `tests/` | all | unit tests |

## Tests

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

## Packaging

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

This installs the requirements, runs every test (and stops if one fails),
then builds `dist\secure-locker.exe` with PyInstaller. Copy that one file to
another Windows PC; Python does not need to be installed there.

## Privacy

Face photos and volunteer data must **never** be committed. `.gitignore`
blocks `data/`, `samples/`, `volunteers/` and `face_data/`. Keep samples in
one of those folders.

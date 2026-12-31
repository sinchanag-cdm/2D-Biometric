# FaceLock interfaces (who calls what)

## How a lock or unlock works

```
UI (ui/main.py)
  -> Workflow.lock / unlock / register        app/workflow.py    (Member 1)
       1. liveness_check()   random blink / turn left / turn right  liveness/liveness.py (Member 4)
       2. get_embedding()    camera -> aligned face -> ArcFace model   face/ (Member 3)
       3. reproduce_key()    face -> 32-byte key, or None            face/face_key.py (Member 3)
       4. lock_file / lock_folder with that key  (AES-256-GCM)      crypto/ (Member 1)
       5. save metadata and log events                             storage/ (Member 2)
```

## The FaceBackend (app/workflow.py)

| Function | Gives back | Real version |
|---|---|---|
| `liveness_check()` | `True` / `False` | `CameraSession.liveness_check` in `app/face_backend.py` |
| `get_embedding()` | embeddings of 7 frames (15 at registration) | `CameraSession.get_embedding` |
| `enroll_key(embedding)` | `(key32, helper_data, salt)` | `face.face_key.enroll_key` |
| `reproduce_key(embedding, helper_data, salt)` | `key32` or `None` | `face.face_key.reproduce_key` |

Liveness and the face check use the same open camera, one straight after the other.

## How the key is protected

The 32-byte key that locks the files is **random**. `helper_data` holds two ways to get it back:

1. **Fuzzy extractor** (`face/fuzzy.py`): face -> 127 bits -> BCH(127,15) decoding with the
   helper data -> secret -> HKDF -> a key that unwraps the file key. Up to 27 flipped bits
   (21%) are corrected. A different person flips about half the bits, so decoding fails.
2. **Template match** (the backup plan): if similarity to the stored average face is at least
   `MATCH_THRESHOLD`, the file key is unwrapped with this laptop's device key
   (`data/device.key`). The stored average face is encrypted with the device key too.
   With a PIN on, the device key AND the PIN (scrypt) are both needed to unwrap it.
   The stored face never changes by itself, only through `replace_face` or `set_pin`.

3. **One-time backup codes** (`Workflow.unlock_with_code`): at registration the user gets
   8 codes like `K7PQ-M2XD-9TRA`. Each code makes a key with scrypt (slow on purpose),
   and that key wraps the same file key. A code works once; then its wrapped copy is wiped.
   Only the salt and the wrapped key are stored, never the code. Wrong codes count towards
   the lockout like failed face checks.

`FACE_MODE` in `face/face_key.py` chooses `"auto"` (both), `"fuzzy"` or `"template"`.

## Workflow functions

| Function | What it does |
|---|---|
| `register(name)` | liveness + face, returns `(user_id, otp_secret)`; codes in `last_backup_codes` |
| `lock(name, path, delete_original=False)` | face check, then lock a file or a folder |
| `unlock(name, locked, out)` | face check, then unlock |
| `unlock_with_code(name, code, locked, out)` | no face: one backup code, used up |
| `new_backup_codes(name)` | face check, fresh codes, old ones stop working |
| `replace_face(name, code=None)` | new pictures, same key; proof: one backup code, or the face |
| `set_pin(name, pin)` | face check, then ask for this PIN too (`None` turns it off) |
| `codes_left(name)` | how many codes are unused |
| `open_locked(name, locked)` | face check, decrypt a private copy into `data/open/`, return an `OpenedItem` |
| `close_opened(item, save=True)` | lock the private copy back into the `.locked` file, delete the copy |
| `restore(name, locked, out)` | unlock for good: original back, `.locked` file and list entry removed |
| `restore_with_code(name, code, locked, out)` | the same with one backup code |

While a file is open, a decrypted copy exists in `data/open/` and its key is in memory.
Both are removed when it is locked again. Mention this in the report as a limitation.

## Member 3 functions

| File | Function | Returns |
|---|---|---|
| `face/detect.py` | `get_landmarks(frame)` | (478, 3) array or `None` (used by liveness too) |
| | `get_face_crop(frame)` | 160x160 BGR aligned face, or `None` |
| | `aligned_crop(frame, landmarks)` | the same crop when you have landmarks |
| `face/embed.py` | `embed_crops(crops)` | list of unit-length embeddings |
| `face/fuzzy.py` | `enrol(frames)` | `(helper_data, key)` |
| | `reproduce(frames, helper_data)` | `key` or `None` |
| | `bit_error_rate(a, b)` | fraction of flipped bits |
| `face/face_key.py` | `enroll_key`, `reproduce_key` | see the table above |

## Security points for the report

- A 2D webcam face carries limited randomness, so the file key is random and the face
  only unwraps it.
- The helper data leaks a little about the face bits (which numbers are most reliable),
  so it is stored like sensitive data, never shared.
- The template fallback ties unlocking to this laptop's `data/device.key`. Anyone with
  full access to the laptop's files could read that key, which is a weaker binding than
  the fuzzy extractor. That's why the report must state which mode was used.
- A printed photo or a replayed video can fool a face match, so liveness runs before every
  face check, with a random challenge each time.
- 2D recognition is affected by light, pose and glasses. Report the measured numbers.
# Interfaces between team members

Each module talks to the others only through the functions below. If you
need to change a name or a return value, agree it with the owner first and
update this file in the same commit.

`main.build_vault()` is the single place where the real modules are plugged
in. Until a module exists, a stub from `auth/stubs.py` (or
`storage/json_store.py`) is used instead, and the app prints a warning.

## Agreed functions

| Function | Module (import path) | Owner | Takes | Returns |
|---|---|---|---|---|
| `enrol(frames)` | `face.fuzzy` | Member 3 | list of camera frames | `(helper_data: bytes, key: bytes)` |
| `reproduce(frames, helper_data)` | `face.fuzzy` | Member 3 | frames, the stored helper bytes | `key: bytes`, or `None` if not recognised |
| `capture_frames()` | `face.camera` | Member 3 | nothing | list of frames for one enrol/unlock |
| `get_landmarks(frame)` | `face` (shared) | Member 3 | one frame | landmark points, or `None` |
| `run_challenge()` | `liveness.challenges` | Member 4 | nothing (uses the camera itself) | `True` / `False` |
| `wrap_key(master, secret)` | `core.keys` | Member 1 | 32-byte master key, secret bytes | wrapped `bytes` |
| `unwrap_key(wrapped, secret)` | `core.keys` | Member 1 | wrapped bytes, secret bytes | 32-byte master key; raises `DecryptionError` |
| `Database()` with `save_record`, `load_record`, `delete_record`, `counter_store` | `storage.db` | Member 2 | see below | see below |
| `log_attempt(folder_id, method, success, reason)` | `storage.logs` | Member 2 | str, str, bool, str | nothing |
| `generate_password(key)` / `verify_password(...)` | `otp` | Member 2 | | `str` / `True` or `False` |

### Rules for Member 3's key
- `reproduce` must return **exactly the same bytes** as `enrol` gave, for the
  same person, every session. Any change and the key unwrap fails.
- At least 16 bytes; 32 is ideal. Member 1 runs it through HKDF, so it does not
  need to be uniformly random, but it must be secret.
- `helper_data` is stored in plain text, so the key must **not** be computable
  from `helper_data` alone (that is the point of the fuzzy extractor).

### Rules for Member 4's liveness
- `run_challenge()` returns `False` for a spoof and for a timeout.
- If the camera cannot be opened, **raise an exception** instead of returning
  `False`: the controller then reports a device error and does not count it
  as a failed attempt.

## Storage interface (Member 2 replaces `storage/json_store.py`)

`storage.db.Database()` must have the same four methods as `JsonStore`:

```python
save_record(folder_id: str, record: dict) -> None
load_record(folder_id: str) -> dict | None
delete_record(folder_id: str) -> None
counter_store(folder_id: str) -> object with:
    load() -> (failures: int, locked_until: float)
    save(failures: int, locked_until: float) -> None
```

A record is a JSON-safe dict (all bytes already base64 text):

| Key | Meaning |
|---|---|
| `folder_path` | absolute path of the protected folder |
| `face_helper` | Member 3's helper data, or `null` |
| `wrapped_face` | master key wrapped with the face key, or `null` |
| `wrapped_password` | master key wrapped with the password, or `null` |
| `wrapped_recovery` | master key wrapped with the recovery code |
| `temp_passkey` | `{"wrapped": str, "expires_at": int}` or `null` |
| `created_at` | unix time |

Store it as-is (e.g. one TEXT column of JSON) or split it into columns, as
long as `load_record` returns the same dict. `tests/test_json_store.py` shows
the expected behaviour; run the same tests against `Database`.

## What the UI calls (Member 2 / Member 4 screens)

The screens only use `vault.Vault`, created with `main.build_vault()`:

| Call | Use |
|---|---|
| `setup(folder, password=None, use_face=True)` | Enrol screen. Show `result.recovery_code` **once**. |
| `unlock(folder, method, secret=None)` | Unlock screen. `method` is `face`, `password`, `recovery_code` or `temp_passkey`. Check `.success`, `.reason`, `.retry_after`; if `.new_recovery_code` is set, show it once. |
| `lock(folder)` | Lock button (after an unlock in the same session). |
| `authenticate(folder, method, secret)` | Prove identity without touching files (before settings changes). |
| `status(folder)` | `locked` / `unlocked` / `interrupted` / `missing` / `not protected` |
| `methods_available(folder)` | Which unlock buttons to show. |
| `make_temp_passkey(folder, seconds)` | Injury case; show the passkey once. |
| `change_password(folder, pw)` / `reenrol_face(folder)` / `remove_protection(folder)` | Settings. |
| `close()` | On app exit: forgets master keys in memory. |

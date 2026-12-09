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

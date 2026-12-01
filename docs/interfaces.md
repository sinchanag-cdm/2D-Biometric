# FaceLock interfaces (who calls what)

## How a lock or unlock works

```
UI (ui/main.py)
  -> Workflow.lock / unlock / register        app/workflow.py    (Member 1)
       1. liveness_check()   random blink / turn left / turn right  liveness/liveness.py (Member 4)
       2. get_embedding()    camera -> tight face crop -> FaceNet   face/ (Member 3)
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

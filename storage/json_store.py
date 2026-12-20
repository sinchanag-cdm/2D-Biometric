"""
storage/json_store.py

A SIMPLE STAND-IN for Member 2's SQLite database (storage/db.py).

It saves, per protected folder:
  - a record (wrapped keys, helper data, temporary passkey)
  - the failed-attempt counters (so a lockout survives closing the app)
into one JSON file. Everything secret in it is already encrypted
("wrapped"); there are no passwords or master keys in this file.

When Member 2's database is ready, give vault.py an object with these
same four methods and nothing else in the project needs to change:
    save_record(folder_id, record)
    load_record(folder_id)          -> record or None
    delete_record(folder_id)
    counter_store(folder_id)        -> object with load() and save(...)
"""

import json
import os

DEFAULT_PATH = os.path.join(os.path.expanduser("~"), ".secure_locker", "vault_data.json")


class JsonStore:

    def __init__(self, path: str = None):
        self.path = path or DEFAULT_PATH
        folder = os.path.dirname(self.path)
        if folder:
            os.makedirs(folder, exist_ok=True)

    # ---- reading and writing the file ----------------------------------

    def _read(self) -> dict:
        if not os.path.exists(self.path):
            return {"records": {}, "counters": {}}
        with open(self.path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _write(self, data: dict) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)          # all-or-nothing, like the folder lock

    # ---- the four methods vault.py uses ---------------------------------

    def save_record(self, folder_id: str, record: dict) -> None:
        data = self._read()
        data["records"][folder_id] = record
        self._write(data)

    def load_record(self, folder_id: str):
        return self._read()["records"].get(folder_id)

    def delete_record(self, folder_id: str) -> None:
        data = self._read()
        data["records"].pop(folder_id, None)
        data["counters"].pop(folder_id, None)
        self._write(data)

    def counter_store(self, folder_id: str):
        return _Counters(self, folder_id)


class _Counters:
    """Same two methods as InMemoryCounterStore in auth/controller.py, but
    saved to the file so the lockout is remembered after a restart."""

    def __init__(self, store: JsonStore, folder_id: str):
        self.store = store
        self.folder_id = folder_id

    def load(self):
        entry = self.store._read()["counters"].get(self.folder_id, {})
        return entry.get("failures", 0), entry.get("locked_until", 0.0)

    def save(self, failures, locked_until):
        data = self.store._read()
        data["counters"][self.folder_id] = {
            "failures": failures,
            "locked_until": locked_until,
        }
        self.store._write(data)
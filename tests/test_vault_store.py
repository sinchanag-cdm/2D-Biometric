from storage.db import Database

RECORD = {
    "folder_path": "C:/data/MyFolder",
    "face_helper": "aGVscGVy",
    "wrapped_face": "d3JhcHBlZA==",
    "wrapped_password": None,
    "wrapped_recovery": "cmVj",
    "temp_passkey": {"wrapped": "dGVtcA==", "expires_at": 1800000000},
    "created_at": 1700000000,
}


def test_save_and_load_round_trip():
    db = Database(":memory:")
    db.save_record("f1", RECORD)
    assert db.load_record("f1") == RECORD


def test_load_missing_returns_none():
    assert Database(":memory:").load_record("nope") is None


def test_save_overwrites():
    db = Database(":memory:")
    db.save_record("f1", RECORD)
    db.save_record("f1", {**RECORD, "wrapped_password": "cHc="})
    assert db.load_record("f1")["wrapped_password"] == "cHc="


def test_delete_removes_record_and_counters():
    db = Database(":memory:")
    db.save_record("f1", RECORD)
    db.counter_store("f1").save(3, 123.5)
    db.delete_record("f1")
    assert db.load_record("f1") is None
    assert db.counter_store("f1").load() == (0, 0.0)


def test_counters_default_and_persist():
    db = Database(":memory:")
    cs = db.counter_store("f1")
    assert cs.load() == (0, 0.0)
    cs.save(4, 999.5)
    assert db.counter_store("f1").load() == (4, 999.5)


def test_folders_are_independent():
    db = Database(":memory:")
    db.counter_store("a").save(2, 10.0)
    assert db.counter_store("b").load() == (0, 0.0)


def test_survives_reopen(tmp_path):
    path = tmp_path / "vault.db"
    db = Database(path)
    db.save_record("f1", RECORD)
    db.counter_store("f1").save(5, 77.0)
    db.close()
    db2 = Database(path)
    assert db2.load_record("f1") == RECORD
    assert db2.counter_store("f1").load() == (5, 77.0)
"""Who is logged in: app/sessions.py."""
from app.sessions import IDLE_MINUTES, Sessions


def _sessions():
    now, gone = [1000.0], []
    return Sessions(clock=lambda: now[0], on_expired=lambda name, uid: gone.append(name)), now, gone


def test_ticket_works_for_its_own_person_until_logout():
    s, _, _ = _sessions()
    alice, bob = s.start("alice", (1, b"a" * 32)), s.start("bob", (2, b"b" * 32))
    assert alice != bob and len(alice) > 30
    assert s.login(alice, "alice") == (1, b"a" * 32)
    assert s.login(alice, "bob") is None and s.login("made up", "alice") is None and s.login(None, "alice") is None
    assert s.end(alice) and not s.end(alice)
    assert s.login(alice, "alice") is None and s.login(bob, "bob")


def test_quiet_sessions_end_and_used_ones_stay():
    s, now, gone = _sessions()
    ticket = s.start("alice", (1, b"a" * 32))
    for _ in range(3):
        now[0] += (IDLE_MINUTES - 1) * 60
        s.touch(ticket)
    assert s.login(ticket, "alice")
    now[0] += IDLE_MINUTES * 60 + 1
    assert s.login(ticket, "alice") is None and gone == ["alice"] and not s._all


def test_overview_has_no_ticket_and_no_key():
    s, _, _ = _sessions()
    ticket = s.start("alice", (1, b"secretsecretsecretsecretsecretse"))
    s.start("alice", (1, b"x" * 32))
    shown = s.active()
    assert [a["username"] for a in shown] == ["alice", "alice"]
    assert ticket not in str(shown) and "secret" not in str(shown) + repr(s._all)
    s.end_user(1)
    assert s.active() == []

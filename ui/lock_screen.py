"""Register, lock and unlock. Only calls Workflow; no crypto or DB here."""
from pathlib import Path

import streamlit as st

from app.workflow import AuthError, LockedOutError


def render(wf):
    st.header("Lock / Unlock")
    tab_reg, tab_lock, tab_unlock = st.tabs(["Register", "Lock a file", "Unlock a file"])

    with tab_reg:
        st.caption("Face + one-time password, done once. Unlocking later needs your face only.")
        username = st.text_input("Username", key="reg_user").strip()
        kind = st.selectbox("Password type", ["TOTP", "HOTP"], key="reg_kind")
        if st.button("Register", disabled=not username):
            try:
                with st.spinner("Look at the camera..."):
                    _, secret = wf.register(username, kind)
                st.success(f"Registered {username}.")
                st.warning("Save this secret in your authenticator app now. It is shown once.")
                st.code(secret)
            except ValueError as e:
                st.error(str(e))
            except AuthError as e:
                st.error(f"Registration failed: {e}")

    with tab_lock:
        username = st.text_input("Username", key="lock_user").strip()
        path = st.text_input("Path of the file to lock", key="lock_path",
                             placeholder=r"C:\Users\you\Documents\statement.pdf")
        out_dir = st.text_input("Save locked file in (optional)", key="lock_out") or None
        delete_orig = st.checkbox("Delete the original after locking",
                                  value=True, key="lock_delete")
        if st.button("Lock with my face", disabled=not (username and path)):
            if not Path(path).is_file():
                st.error("File not found. Check the path.")
            else:
                _run(lambda: wf.lock(username, path, out_dir, delete_original=delete_orig),
                     ok=lambda p: f"Locked. Saved as {p}")

    with tab_unlock:
        username = st.text_input("Username", key="unlock_user").strip()
        locked = st.text_input("Path of the locked file", key="unlock_path")
        out = st.text_input("Save unlocked file as", key="unlock_out")
        if st.button("Unlock with my face", disabled=not (username and locked and out)):
            if not Path(locked).is_file():
                st.error("Locked file not found. Check the path.")
            else:
                _run(lambda: wf.unlock(username, locked, out),
                     ok=lambda p: f"Unlocked. Saved as {p}")


def _run(action, ok):
    try:
        with st.spinner("Look at the camera..."):
            result = action()
        st.success(ok(result))
    except LockedOutError as e:
        st.error(str(e))
    except AuthError as e:
        st.error(f"Not unlocked: {e}")
    except Exception as e:  # keep the demo from crashing on file errors
        st.error(f"Something went wrong: {e}")
"""Main window. Run from the project root:  streamlit run ui/app.py"""
import sys
from pathlib import Path

# make `app`, `storage`, `crypto`, `otp` importable when run via streamlit
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import hashlib
import os 

import streamlit as st

from app.workflow import FaceBackend, Workflow
from storage.db import Database

DB_PATH = "data/app.db"  # TODO: change to whatever your Database() expects


def build_backend() -> FaceBackend:
    def get_embedding():
        return [0.1] * 128

    def liveness_check():
        return st.session_state.get("stub_liveness", True)

    def enroll_key(embedding):
        salt = os.urandom(16)  # different per user, so keys differ
        key = hashlib.sha256(salt + str(embedding).encode()).digest()
        return key, b"stub-helper", salt

    def reproduce_key(embedding, helper_data, salt):
        if not st.session_state.get("stub_match", True):
            return None
        return hashlib.sha256(salt + str(embedding).encode()).digest()

    return FaceBackend(get_embedding, liveness_check, enroll_key, reproduce_key)


@st.cache_resource
def get_workflow() -> Workflow:
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    return Workflow(Database(DB_PATH), build_backend())


def main():
    st.set_page_config(page_title="Face Key Lock", layout="centered")
    wf = get_workflow()

    st.sidebar.checkbox("Stub: liveness passes", value=True, key="stub_liveness")
    st.sidebar.checkbox("Stub: face matches", value=True, key="stub_match")

    # imported here so each screen stays a thin module
    from ui import generator_screen, lock_screen, log_screen

    pages = {
        "Lock / Unlock": lock_screen.render,
        "Key generator": generator_screen.render,
        "Logs": log_screen.render,
    }
    choice = st.sidebar.radio("Go to", list(pages))
    pages[choice](wf)


if __name__ == "__main__":
    main()
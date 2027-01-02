"""What setup/launch.py starts: ui/app.py, with two additions around it.

  1. Video and sound of a locked file must not stay in the browser's cache on the disk.
  2. The face models load while the browser is still opening, so the first check starts sooner.
"""
import os
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st
from starlette.middleware import Middleware


class NoStore:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def _send(message):
            if message["type"] == "http.response.start" and "/media/" in scope.get("path", ""):
                kept = [(k, v) for k, v in message["headers"] if k.lower() != b"cache-control"]
                message = {**message, "headers": [*kept, (b"cache-control", b"no-store")]}
            await send(message)
        await self.app(scope, receive, _send if scope["type"] == "http" else send)


def _load_models() -> None:
    from app.face_backend import start_warmup_async
    start_warmup_async()


if os.environ.get("FACEVAULT_REAL_FACE") == "1" and not globals().get("app"):
    threading.Thread(target=_load_models, daemon=True).start()

app = st.App("app.py", middleware=[Middleware(NoStore)])

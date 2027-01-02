"""Start FaceVault on this laptop and open it in the browser."""
import os
import subprocess
import sys
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
PORT = "8511"  # not Streamlit's usual 8501, so it never clashes with another project
URL = f"http://127.0.0.1:{PORT}"


def already_running() -> bool:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(f"{URL}/_stcore/health", timeout=2).status == 200
    except OSError:
        return False


def main() -> int:
    if already_running():
        webbrowser.open(URL)
        return 0
    env = dict(os.environ, FACEVAULT_REAL_FACE="1", DEEPFACE_HOME=str(ROOT))
    print("FaceVault is starting. Your browser will open by itself.")
    print("Keep this window open while you use FaceVault. Close it to stop FaceVault.\n")
    return subprocess.call(
        [
            sys.executable, "-m", "streamlit", "run", "ui/serve.py",
            "--server.address", "127.0.0.1",   # only this laptop can open it
            "--server.port", PORT,
            "--server.showEmailPrompt", "false",
            "--server.fileWatcherType", "none",
            "--browser.gatherUsageStats", "false",
            "--client.toolbarMode", "minimal",
        ],
        cwd=APP,
        env=env,
    )


if __name__ == "__main__":
    sys.exit(main())

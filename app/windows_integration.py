"""Make Windows open FaceLock when you double-click a .locked file.

    python -m app.windows_integration            turn it on
    python -m app.windows_integration --undo     turn it off

It only writes to YOUR user's part of the registry (HKEY_CURRENT_USER), so no
administrator rights are needed and nothing changes for other users of the laptop.
Double-click a .locked file afterwards -> FaceLock opens -> face check -> the file opens.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROG_ID = "FaceLock.LockedFile"


def _command() -> str:
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")           # pythonw = no black console window
    if not pythonw.exists():
        pythonw = exe
    return f'"{pythonw}" "{ROOT / "ui" / "main.py"}" --open "%1"'


def register() -> str:
    import winreg

    base = r"Software\Classes"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base}\.locked") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, PROG_ID)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base}\{PROG_ID}") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "FaceLock locked file")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base}\{PROG_ID}\shell\open\command") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, _command())
    _refresh()
    return _command()


def unregister() -> None:
    import winreg

    for path in (rf"Software\Classes\{PROG_ID}\shell\open\command",
                 rf"Software\Classes\{PROG_ID}\shell\open",
                 rf"Software\Classes\{PROG_ID}\shell",
                 rf"Software\Classes\{PROG_ID}",
                 r"Software\Classes\.locked"):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
        except FileNotFoundError:
            pass
    _refresh()


def is_registered() -> bool:
    if not sys.platform.startswith("win"):
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\.locked") as k:
            return winreg.QueryValue(k, "") == PROG_ID
    except OSError:
        return False


def _refresh():
    """Tell Explorer that file types changed, so it picks this up straight away."""
    import ctypes
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)


if __name__ == "__main__":
    if not sys.platform.startswith("win"):
        raise SystemExit("This only works on Windows.")
    if "--undo" in sys.argv:
        unregister()
        print("Done: .locked files are no longer opened by FaceLock.")
    else:
        print("Done: double-clicking a .locked file now opens FaceLock.")
        print("Command:", register())

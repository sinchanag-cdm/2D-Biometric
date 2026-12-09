"""Shows recorded attempts. Only calls the logger."""
import pandas as pd
import streamlit as st


def fetch_logs(wf, limit: int = 200):
    """TODO: point this at the real read function in storage/logs.py or db.py.

    It tries a few common names so it may work as is.
    """
    for obj in (wf.log, wf.db):
        for name in ("get_logs", "recent", "list_events", "get_events", "all_events"):
            fn = getattr(obj, name, None)
            if callable(fn):
                try:
                    return fn(limit)
                except TypeError:
                    return fn()
    raise AttributeError("No log-reading function found. Edit fetch_logs() in ui/log_screen.py")


def render(wf):
    st.header("Logs")
    st.button("Refresh")
    try:
        rows = fetch_logs(wf)
    except AttributeError as e:
        st.error(str(e))
        return
    if not rows:
        st.info("No attempts recorded yet. Register or unlock to see entries here.")
        return

    df = pd.DataFrame([dict(r) for r in rows])

    # show the user's name instead of the numeric id, when the name is available
    if "username" in df.columns:
        df["username"] = df["username"].fillna("(unknown)")
        df = df.drop(columns=["user_id"], errors="ignore")
        first = [c for c in ("time", "username") if c in df.columns]
        df = df[first + [c for c in df.columns if c not in first]]

    st.dataframe(df, use_container_width=True, hide_index=True)
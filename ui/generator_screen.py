"""One-time password screen. Only calls wf.otp and wf.db; no OTP maths here."""
import streamlit as st


def render(wf):
    st.header("Key generator")
    st.caption(
        "The one-time password is used at registration only. "
        "Unlocking later needs your face, not a code."
    )

    st.subheader("Confirm your one-time password")
    st.write(
        "After registering, enter the current code from your authenticator app "
        "to check that it was set up correctly."
    )

    username = st.text_input("Username", key="otp_user").strip()
    kind = st.selectbox("Password type", ["TOTP", "HOTP"], key="otp_kind")
    code = st.text_input("Code", key="otp_code", max_chars=8).strip()

    if st.button("Check code", disabled=not (username and code)):
        if not code.isdigit():
            st.error("The code should contain digits only.")
            return

        user = wf.db.get_user(username)
        if user is None:
            st.error("Unknown user. Register on the Lock / Unlock page first.")
            return

        if wf.otp.verify(user["id"], kind, code):
            st.success("Code accepted.")
        else:
            st.error(
                "Code not accepted. Check the password type, wait for the next "
                "code if it just changed, and try again."
            )
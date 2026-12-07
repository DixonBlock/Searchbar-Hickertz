"""Single-owner authentication for the Streamlit app."""

import hashlib
import hmac

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from interface_language import language_button, text


def require_login() -> None:
    try:
        team_config = st.secrets.get("team_auth")
    except StreamlitSecretNotFoundError:
        team_config = None
    if team_config is not None:
        from team_auth import require_team_login

        require_team_login(team_config)
        return

    language_button()
    try:
        config = st.secrets["app_auth"]
        username = config["username"]
        salt = bytes.fromhex(config["salt"])
        password_hash = bytes.fromhex(config["password_hash"])
        if not isinstance(username, str) or not username.strip():
            raise ValueError("Missing username")
        if len(salt) != 16 or len(password_hash) != 32:
            raise ValueError("Invalid password configuration")
    except (StreamlitSecretNotFoundError, KeyError, TypeError, ValueError):
        st.error(text("Sign-in is unavailable. The app owner needs to configure access."))
        st.stop()

    account = (username, salt, password_hash)
    if st.session_state.get("_authenticated_account") == account:
        st.sidebar.button(text("Sign out"), on_click=st.session_state.clear)
        return

    if "_authenticated_account" in st.session_state:
        st.session_state.clear()

    st.title(text("Hickertz Quick Search"))
    with st.form("sign_in", clear_on_submit=True):
        entered_username = st.text_input(text("Username"), max_chars=256)
        entered_password = st.text_input(text("Password"), type="password", max_chars=1024)
        submitted = st.form_submit_button(text("Sign in"), type="primary")

    if submitted:
        attempt_hash = hashlib.scrypt(
            entered_password.encode(), salt=salt, n=2**17, r=8, p=1, maxmem=256 * 1024**2, dklen=32
        )
        username_matches = hmac.compare_digest(entered_username.encode(), username.encode())
        password_matches = hmac.compare_digest(attempt_hash, password_hash)
        if username_matches and password_matches:
            st.session_state["_authenticated_account"] = account
            st.rerun()
        st.error(text("Invalid username or password."))

    st.stop()

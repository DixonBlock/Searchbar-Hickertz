"""Password login backed by PostgreSQL and the Notion App Access list."""

import hashlib
import hmac
import json
import re
import secrets
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate
from pathlib import Path
from time import time
from urllib.parse import urlencode, urlsplit

import psycopg
import requests
import streamlit as st
from psycopg.rows import dict_row

from interface_language import interface_switches, text


def _password_hash(password, salt):
    return hashlib.scrypt(
        password.encode(), salt=salt, n=2**17, r=8, p=1,
        maxmem=256 * 1024**2, dklen=32,
    )


def _token_hash(token):
    return hashlib.sha256(token.encode()).digest()


SIGN_IN_STATES = ("Active", "Inactive")
SETUP_STATES = (*SIGN_IN_STATES, "Unapproved")
MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 1024
SESSION_IDLE_SECONDS = 6 * 60 * 60
SESSION_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")


class TeamAuth:
    cookie_name = "__Host-hickertz-session"

    def __init__(self, config):
        self.config = config
        self.source = config["notion_data_source_id"]
        self.app_url = config["app_url"].rstrip("/")
        url = urlsplit(self.app_url)
        if url.scheme != "https" or not url.netloc or url.query or url.fragment:
            raise ValueError("An HTTPS app URL is required")
        self.headers = {
            "Authorization": f"Bearer {config['notion_token']}",
            "Notion-Version": "2025-09-03",
        }

    def _notion(self, method, path, body=None):
        response = requests.request(
            method, f"https://api.notion.com/v1/{path}",
            headers=self.headers, json=body, timeout=10,
        )
        response.raise_for_status()
        return response.json()

    def _find(self, email):
        result = self._notion("POST", f"data_sources/{self.source}/query", {
            "page_size": 2,
            "filter": {"property": "Email", "email": {"equals": email}},
        })
        if len(result["results"]) != 1 or result["has_more"]:
            return None
        return result["results"][0]

    @staticmethod
    def _state(page):
        if page["archived"] or page.get("in_trash"):
            return None
        return (page["properties"]["State"]["select"] or {}).get("name")

    def _set_state(self, page, state):
        return self._notion("PATCH", f"pages/{page['id']}", {
            "properties": {"State": {"select": {"name": state}}},
        })

    def interface_preferences(self, page_id):
        properties = self._notion("GET", f"pages/{page_id}")["properties"]
        language = properties.get("Language Preference", {}).get("select") or {}
        theme = properties.get("Theme Preference", {}).get("select") or {}
        return (
            "English" if language.get("name") == "English" else "German",
            "Dark" if theme.get("name") == "Dark" else "Light",
        )

    def save_language_preference(self, page_id, language):
        self._save_preference(page_id, "Language Preference", language)

    def save_theme_preference(self, page_id, theme):
        self._save_preference(page_id, "Theme Preference", theme)

    def _save_preference(self, page_id, property_name, value):
        self._notion("PATCH", f"pages/{page_id}", {
            "properties": {property_name: {"select": {"name": value}}},
        })

    def _connection(self):
        return psycopg.connect(self.config["database_url"], connect_timeout=5, row_factory=dict_row)

    def _send_link(self, email, token):
        config = self.config
        message = EmailMessage()
        message["From"] = config["smtp_from"]
        message["To"] = email
        message["Subject"] = text("Set your Hickertz App password")
        link = f"{self.app_url}/?{urlencode({'reset': token})}"
        message.set_content(
            text("Use this link within 20 minutes to set a new password:")
            + f"\n\n{link}\n\n"
            + text("If you did not request this, contact your Hickertz app administrator.")
        )
        with smtplib.SMTP(config["smtp_host"], int(config.get("smtp_port", 587)), timeout=10) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if config.get("smtp_username"):
                smtp.login(config["smtp_username"], config["smtp_password"])
            smtp.send_message(message)

    def _issue_token(self, connection, page_id, email):
        token = secrets.token_urlsafe(32)
        connection.execute(
            """UPDATE app_credentials SET reset_hash=%s,
               reset_email=%s, reset_expires=now() + interval '20 minutes' WHERE notion_id=%s""",
            (_token_hash(token), email, page_id),
        )
        return token

    def _synchronize_lock(self, connection, page, record):
        state = self._state(page)
        if record["failures"] < 5:
            return state
        if state in SIGN_IN_STATES and not record["lock_pending"]:
            connection.execute(
                """UPDATE app_credentials SET failures=0, reset_hash=NULL,
                   reset_email=NULL, reset_expires=NULL, lock_pending=false WHERE notion_id=%s""",
                (page["id"],),
            )
            return state
        if state in SIGN_IN_STATES:
            self._set_state(page, "Locked")
            state = "Locked"
        if state == "Locked" and record["lock_pending"]:
            connection.execute(
                "UPDATE app_credentials SET lock_pending=false WHERE notion_id=%s", (page["id"],),
            )
        if state == "Locked" and record["expired"]:
            self._set_state(page, "Disabled")
            return "Disabled"
        return state

    def submit(self, email, password, setup=False):
        page = self._find(email)
        if not page:
            return None
        page_id = page["id"]
        token = None
        session_token = None
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO app_credentials (notion_id) VALUES (%s) ON CONFLICT DO NOTHING",
                (page_id,),
            )
            record = connection.execute(
                """SELECT *, reset_expires <= now() AS expired
                   FROM app_credentials WHERE notion_id=%s FOR UPDATE""", (page_id,),
            ).fetchone()
            page = self._notion("GET", f"pages/{page_id}")
            if self._state(page) is None or page["properties"]["Email"]["email"] != email:
                return None
            state = self._synchronize_lock(connection, page, record)
            if setup and state in SETUP_STATES and record["password_hash"] is None:
                if record["reset_expires"] is None or record["expired"]:
                    token = self._issue_token(connection, page_id, email)
            elif not setup and state in SIGN_IN_STATES and record["password_hash"] is not None:
                supplied = _password_hash(password, record["salt"])
                if hmac.compare_digest(supplied, record["password_hash"]):
                    connection.execute("UPDATE app_credentials SET failures=0 WHERE notion_id=%s", (page_id,))
                    session_token = secrets.token_urlsafe(32)
                    connection.execute(
                        """INSERT INTO app_sessions (token_hash, notion_id, expires_at, presence_until)
                           VALUES (%s, %s, now() + make_interval(secs => %s), now() + interval '2 minutes')""",
                        (_token_hash(session_token), page_id, SESSION_IDLE_SECONDS),
                    )
                    if self._state(page) != "Active":
                        self._set_state(page, "Active")
                else:
                    failures = min(record["failures"] + 1, 5) if record["failures"] < 5 else 1
                    connection.execute(
                        "UPDATE app_credentials SET failures=%s, lock_pending=%s WHERE notion_id=%s",
                        (failures, failures == 5, page_id),
                    )
                    if failures == 5:
                        connection.execute("DELETE FROM app_sessions WHERE notion_id=%s", (page_id,))
                        token = self._issue_token(connection, page_id, email)
        if token:
            if record["password_hash"] is not None:
                # The durable lock is already committed, even if Notion or email is unavailable.
                with self._connection() as connection:
                    pending = connection.execute(
                        """SELECT *, reset_expires <= now() AS expired FROM app_credentials
                           WHERE notion_id=%s FOR UPDATE""", (page_id,),
                    ).fetchone()
                    if pending["reset_hash"] != _token_hash(token):
                        return None
                    page = self._notion("GET", f"pages/{page_id}")
                    if self._synchronize_lock(connection, page, pending) != "Locked":
                        return None
            self._send_link(email, token)
        if session_token is not None:
            return page_id, session_token
        return None

    def reset(self, token, password):
        with self._connection() as connection:
            record = connection.execute(
                """SELECT *, reset_expires <= now() AS expired
                   FROM app_credentials WHERE reset_hash=%s FOR UPDATE""",
                (_token_hash(token),),
            ).fetchone()
            if not record:
                return False
            page = self._notion("GET", f"pages/{record['notion_id']}")
            state = self._synchronize_lock(connection, page, record)
            reset_states = ("Locked",) if record["failures"] >= 5 else SETUP_STATES
            if record["expired"] or page["properties"]["Email"]["email"] != record["reset_email"] or state not in reset_states:
                return False
            salt = secrets.token_bytes(16)
            password_hash = _password_hash(password, salt)
            connection.execute(
                """UPDATE app_credentials SET salt=%s, password_hash=%s, failures=0,
                   reset_hash=NULL, reset_email=NULL, reset_expires=NULL, lock_pending=false WHERE notion_id=%s""",
                (salt, password_hash, page["id"]),
            )
            connection.execute("DELETE FROM app_sessions WHERE notion_id=%s", (page["id"],))
            if state == "Locked":
                self._set_state(page, "Inactive")
                state = "Inactive"
        return state

    def _lock_account(self, connection, page_id):
        return connection.execute(
            """SELECT *, reset_expires <= now() AS expired
               FROM app_credentials WHERE notion_id=%s FOR UPDATE""", (page_id,),
        ).fetchone()

    def find_browser_session(self, token):
        if not SESSION_TOKEN_PATTERN.fullmatch(token):
            return None
        with self._connection() as connection:
            entry = connection.execute(
                """SELECT notion_id FROM app_sessions
                   WHERE token_hash=%s AND expires_at > now()""",
                (_token_hash(token),),
            ).fetchone()
        return (str(entry["notion_id"]), token) if entry else None

    def session_valid(self, session, *, activity=False):
        page_id, token = session
        with self._connection() as connection:
            record = self._lock_account(connection, page_id)
            if not record:
                return False
            page = self._notion("GET", f"pages/{page_id}")
            if self._synchronize_lock(connection, page, record) not in SIGN_IN_STATES:
                connection.execute("DELETE FROM app_sessions WHERE notion_id=%s", (page_id,))
                return False
            renewed = connection.execute(
                """UPDATE app_sessions
                   SET presence_until=now() + interval '2 minutes',
                       expires_at=CASE WHEN %s THEN now() + make_interval(secs => %s) ELSE expires_at END
                   WHERE token_hash=%s AND notion_id=%s AND expires_at > now()""",
                (activity, SESSION_IDLE_SECONDS, _token_hash(token), page_id),
            ).rowcount
            if renewed and self._state(page) != "Active":
                self._set_state(page, "Active")
            elif not renewed:
                self._update_presence(connection, page)
            return bool(renewed)

    def _update_presence(self, connection, page):
        page_id = page["id"]
        live = connection.execute(
            """SELECT 1 FROM app_sessions
               WHERE notion_id=%s AND expires_at > now() AND presence_until > now() LIMIT 1""",
            (page_id,),
        ).fetchone()
        if not live and self._state(page) == "Active":
            self._set_state(page, "Inactive")
        connection.execute(
            "DELETE FROM app_sessions WHERE notion_id=%s AND expires_at <= now()", (page_id,),
        )

    def sign_out(self, session):
        page_id, token = session
        with self._connection() as connection:
            if not self._lock_account(connection, page_id):
                return
            connection.execute("DELETE FROM app_sessions WHERE token_hash=%s", (_token_hash(token),))
            page = self._notion("GET", f"pages/{page_id}")
            self._update_presence(connection, page)


def require_team_login(config):
    try:
        _show_login(TeamAuth(config))
    except (requests.RequestException, psycopg.Error, OSError, smtplib.SMTPException, KeyError, ValueError):
        st.error(text("Sign-in is temporarily unavailable. Contact the app administrator for help."))
        st.stop()


def _set_browser_cookie(name, token=None):
    expires = formatdate(time() + SESSION_IDLE_SECONDS if token else 0, usegmt=True)
    cookie = f"{name}={token or ''}; Expires={expires}; Path=/; Secure; SameSite=Strict"
    # Streamlit exposes request cookies read-only. Only the opaque session token
    # crosses this boundary. PostgreSQL retains its hash and enforces expiry.
    st.html(f"<script>document.cookie = {json.dumps(cookie)};</script>", unsafe_allow_javascript=True)


def clear_team_session():
    st.session_state.clear()
    st.session_state["_ignore_browser_session"] = True
    st.session_state["_clear_browser_cookie"] = True


def _show_signed_in(auth):
    session = st.session_state.get("_team_session")
    browser_token = None
    if not session and not st.session_state.get("_ignore_browser_session"):
        cookie = st.context.cookies.get(auth.cookie_name)
        if isinstance(cookie, str) and cookie:
            browser_token = cookie
            session = auth.find_browser_session(browser_token)

    if session and auth.session_valid(session, activity=True):
        if browser_token:
            language, theme = auth.interface_preferences(session[0])
            st.session_state["_interface_language"] = language
            st.session_state["_interface_theme"] = theme
            st.session_state["_team_session"] = session
        _set_browser_cookie(auth.cookie_name, session[1])
        interface_switches(
            save_language=lambda language: auth.save_language_preference(session[0], language),
            save_theme=lambda theme: auth.save_theme_preference(session[0], theme),
        )
        with st.sidebar:
            _show_session_controls(auth, session)
        return True
    if session or browser_token:
        clear_team_session()
    if st.session_state.pop("_clear_browser_cookie", False):
        _set_browser_cookie(auth.cookie_name)

    return False


def _show_login(auth):
    reset_requested = st.query_params.get("reset") or st.session_state.get("_password_reset_token")
    if not reset_requested and _show_signed_in(auth):
        return

    interface_switches()
    st.title("Hickertz App")
    incoming_token = st.query_params.get("reset")
    if incoming_token is not None:
        del st.query_params["reset"]
        st.session_state["_password_reset_token"] = incoming_token
    reset_token = st.session_state.get("_password_reset_token")
    if reset_token:
        st.markdown("**" + text("Password requirements") + "**")
        st.caption(text("Use {min} to {max} characters. Enter the same password in both fields.").format(
            min=MIN_PASSWORD_LENGTH, max=MAX_PASSWORD_LENGTH,
        ))
        with st.form("team_reset", clear_on_submit=True):
            with st.container(key="password_pair"):
                password = st.text_input(text("New password"), type="password", max_chars=MAX_PASSWORD_LENGTH, autocomplete="new-password")
                repeat = st.text_input(text("Confirm password"), type="password", max_chars=MAX_PASSWORD_LENGTH, autocomplete="new-password")
            if st.form_submit_button(text("Set password"), type="primary"):
                if password != repeat or not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
                    st.error(text("Enter matching passwords of at least {min} characters.").format(min=MIN_PASSWORD_LENGTH))
                else:
                    state = auth.reset(reset_token, password) if len(reset_token) <= 64 else None
                    if state:
                        st.session_state.pop("_password_reset_token", None)
                        st.session_state.pop("_register", None)
                        st.session_state["_password_updated"] = state
                        st.rerun()
                    st.error(text("This link is invalid or expired. Contact the app administrator."))
        st.html(Path(__file__).parent / "assets" / "password-match.html", unsafe_allow_javascript=True)
        if st.button(text("Back to sign in"), type="tertiary"):
            st.session_state.pop("_password_reset_token", None)
            st.session_state.pop("_register", None)
            st.rerun()
        st.stop()

    password_state = st.session_state.pop("_password_updated", None)
    if password_state == "Unapproved":
        st.success(text("Password set. An administrator must approve your account before you can sign in."))
    elif password_state:
        st.success(text("Password set. You can now sign in."))
    if st.session_state.get("_register"):
        _show_registration(auth)
        st.stop()

    st.caption(text("Approval is required for new accounts."))
    with st.form("team_sign_in"):
        email = st.text_input(text("Email"), max_chars=254)
        password = st.text_input(text("Password"), type="password", max_chars=MAX_PASSWORD_LENGTH)
        sign_in = st.form_submit_button(text("Sign in"), type="primary")
        register = st.form_submit_button(
            text("No account? Register here."), type="tertiary", key="open_registration",
        )
    if register:
        st.session_state["_register"] = True
        st.session_state["_register_email"] = email
        st.rerun()
    if sign_in:
        session = auth.submit(email.strip().lower(), password)
        if session:
            language, theme = auth.interface_preferences(session[0])
            st.session_state["_interface_language"] = language
            st.session_state["_interface_theme"] = theme
            st.session_state["_team_session"] = session
            st.rerun()
        st.error(text("Sign-in failed. Check your email and password or contact the app administrator."))

    st.stop()


def _show_registration(auth):
    st.subheader(text("Register"))
    if st.session_state.pop("_setup_requested", False):
        st.info(text("If the account is eligible, you'll receive a setup link by email."))
    prefilled_email = st.session_state.pop("_register_email", None)
    if prefilled_email is not None:
        st.session_state["registration_email"] = prefilled_email
    with st.form("team_registration", clear_on_submit=True):
        email = st.text_input(text("Email"), max_chars=254, key="registration_email")
        if st.form_submit_button(text("Send registration link"), type="primary"):
            auth.submit(email.strip().lower(), "", setup=True)
            st.session_state["_setup_requested"] = True
            st.rerun()
    if st.button(text("Back to sign in"), type="tertiary"):
        st.session_state.pop("_register", None)
        st.rerun()


@st.fragment(run_every="30s")
def _show_session_controls(auth, session):
    try:
        if st.button(text("Sign out")):
            auth.sign_out(session)
            clear_team_session()
            st.rerun()
        if not auth.session_valid(session):
            clear_team_session()
            st.rerun()
    except (requests.RequestException, psycopg.Error, OSError, KeyError, ValueError):
        clear_team_session()
        st.rerun()


def reconcile_account_states():
    """Update Notion when recovery windows or browser sessions expire."""
    auth = TeamAuth(st.secrets["team_auth"])
    with auth._connection() as connection:
        accounts = connection.execute(
            """SELECT notion_id FROM app_credentials
               WHERE failures=5 AND reset_expires <= now()
               UNION SELECT notion_id FROM app_sessions WHERE presence_until <= now() OR expires_at <= now()"""
        ).fetchall()

    for item in accounts:
        page_id = item["notion_id"]
        with auth._connection() as connection:
            record = auth._lock_account(connection, page_id)
            if record:
                page = auth._notion("GET", f"pages/{page_id}")
                state = auth._synchronize_lock(connection, page, record)
                if state in SIGN_IN_STATES:
                    auth._update_presence(connection, page)
                else:
                    connection.execute("DELETE FROM app_sessions WHERE notion_id=%s", (page_id,))


if __name__ == "__main__":
    reconcile_account_states()

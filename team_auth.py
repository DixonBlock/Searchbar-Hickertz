"""Password login backed by PostgreSQL and the Notion App Access list."""

import hashlib
import hmac
import secrets
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlencode, urlsplit

import psycopg
import requests
import streamlit as st
from psycopg.rows import dict_row


def _password_hash(password, salt):
    return hashlib.scrypt(
        password.encode(), salt=salt, n=2**17, r=8, p=1,
        maxmem=256 * 1024**2, dklen=32,
    )


def _token_hash(token):
    return hashlib.sha256(token.encode()).digest()


class TeamAuth:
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

    def _connection(self):
        return psycopg.connect(self.config["database_url"], connect_timeout=5, row_factory=dict_row)

    def _send_link(self, email, token):
        config = self.config
        message = EmailMessage()
        message["From"] = config["smtp_from"]
        message["To"] = email
        message["Subject"] = "Set your Hickertz Quick Search password"
        link = f"{self.app_url}/?{urlencode({'reset': token})}"
        message.set_content(
            f"Use this link within 20 minutes to set a new password:\n\n{link}\n\n"
            "If you did not request this, contact your Hickertz app administrator."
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
        if state == "Active" and not record["lock_pending"]:
            connection.execute(
                """UPDATE app_credentials SET failures=0, reset_hash=NULL,
                   reset_email=NULL, reset_expires=NULL, lock_pending=false WHERE notion_id=%s""",
                (page["id"],),
            )
            return state
        if state == "Active":
            self._set_state(page, "Locked")
            state = "Locked"
        if state == "Locked" and record["lock_pending"]:
            connection.execute(
                "UPDATE app_credentials SET lock_pending=false WHERE notion_id=%s", (page["id"],),
            )
        if state == "Locked" and record["expired"]:
            self._set_state(page, "Recovery expired")
            return "Recovery expired"
        return state

    def submit(self, email, password, setup=False):
        page = self._find(email)
        if not page:
            return None
        page_id = page["id"]
        token = None
        session_version = None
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
            if self._synchronize_lock(connection, page, record) != "Active":
                return None

            if record["password_hash"] is None:
                if setup and (record["reset_expires"] is None or record["expired"]):
                    token = self._issue_token(connection, page_id, email)
            elif not setup:
                supplied = _password_hash(password, record["salt"])
                if hmac.compare_digest(supplied, record["password_hash"]):
                    connection.execute("UPDATE app_credentials SET failures=0 WHERE notion_id=%s", (page_id,))
                    session_version = record["password_hash"]
                else:
                    failures = min(record["failures"] + 1, 5) if record["failures"] < 5 else 1
                    connection.execute(
                        "UPDATE app_credentials SET failures=%s, lock_pending=%s WHERE notion_id=%s",
                        (failures, failures == 5, page_id),
                    )
                    if failures == 5:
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
        if session_version is not None:
            return page_id, session_version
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
            if record["expired"] or page["properties"]["Email"]["email"] != record["reset_email"] or (
                state != ("Locked" if record["failures"] >= 5 else "Active")
            ):
                return False
            salt = secrets.token_bytes(16)
            password_hash = _password_hash(password, salt)
            connection.execute(
                """UPDATE app_credentials SET salt=%s, password_hash=%s, failures=0,
                   reset_hash=NULL, reset_email=NULL, reset_expires=NULL, lock_pending=false WHERE notion_id=%s""",
                (salt, password_hash, page["id"]),
            )
            if state == "Locked":
                self._set_state(page, "Active")
        return True

    def session_valid(self, session):
        page_id, version = session
        with self._connection() as connection:
            record = connection.execute(
                """SELECT *, reset_expires <= now() AS expired
                   FROM app_credentials WHERE notion_id=%s FOR UPDATE""", (page_id,),
            ).fetchone()
            if not record:
                return False
            page = self._notion("GET", f"pages/{page_id}")
            return (
                self._synchronize_lock(connection, page, record) == "Active"
                and record["password_hash"] == version
            )


def require_team_login(config):
    try:
        _show_login(TeamAuth(config))
    except (requests.RequestException, psycopg.Error, OSError, smtplib.SMTPException, KeyError, ValueError):
        st.error("Sign-in is temporarily unavailable. Contact the app administrator for help.")
        st.stop()


def _show_login(auth):
    session = st.session_state.get("_team_session")
    if session and auth.session_valid(session):
        st.sidebar.button("Sign out", on_click=st.session_state.clear)
        return
    if session:
        st.session_state.clear()

    st.title("Hickertz Quick Search")
    reset_token = st.query_params.get("reset")
    if reset_token:
        with st.form("team_reset", clear_on_submit=True):
            password = st.text_input("New password", type="password", max_chars=1024)
            repeat = st.text_input("Confirm password", type="password", max_chars=1024)
            if st.form_submit_button("Set password", type="primary"):
                if password != repeat or len(password) < 15:
                    st.error("Enter matching passwords of at least 15 characters.")
                elif len(reset_token) <= 64 and auth.reset(reset_token, password):
                    st.query_params.pop("reset", None)
                    st.session_state["_password_updated"] = True
                    st.rerun()
                else:
                    st.error("This link is invalid or expired. Contact the app administrator.")
        st.stop()

    if st.session_state.pop("_password_updated", False):
        st.success("Password set. You can now sign in.")
    with st.form("team_sign_in", clear_on_submit=True):
        email = st.text_input("Email", max_chars=254)
        password = st.text_input("Password", type="password", max_chars=1024)
        sign_in = st.form_submit_button("Sign in", type="primary")
        setup = st.form_submit_button("Set up my password")
    if sign_in or setup:
        session = auth.submit(email.strip().lower(), password, setup=setup)
        if session:
            st.session_state["_team_session"] = session
            st.rerun()
        if setup:
            st.info("If the account is eligible, you'll receive a setup link by email.")
        else:
            st.error("Sign-in failed. Check your email and password or contact the app administrator.")
    st.stop()


def reconcile_expired_locks():
    """Update Notion when locks expire without a visit to the app."""
    auth = TeamAuth(st.secrets["team_auth"])
    with auth._connection() as connection:
        expired = connection.execute(
            """SELECT notion_id FROM app_credentials
               WHERE failures=5 AND reset_expires <= now()"""
        ).fetchall()

    for item in expired:
        page_id = item["notion_id"]
        with auth._connection() as connection:
            record = connection.execute(
                """SELECT *, reset_expires <= now() AS expired
                   FROM app_credentials WHERE notion_id=%s FOR UPDATE""", (page_id,),
            ).fetchone()
            if record and record["expired"] and record["failures"] == 5:
                page = auth._notion("GET", f"pages/{page_id}")
                auth._synchronize_lock(connection, page, record)


if __name__ == "__main__":
    reconcile_expired_locks()

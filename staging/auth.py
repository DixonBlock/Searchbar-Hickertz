"""Private, disposable Cloud preview. No production service clients are used."""
import os
from pathlib import Path
from uuid import UUID

import pgserver
import psycopg
import streamlit as st
from psycopg.rows import dict_row

from team_auth import SETUP_STATES, TeamAuth, _show_login, _token_hash, clear_team_session
from interface_language import text

ROOT = Path(__file__).resolve().parents[1]
ACCOUNT = UUID("40448000-63dc-4ed1-b861-33ca9dfcbd1d")
EMAIL = "test@example.com"


@st.cache_resource
def initialize():
    db = Path(os.environ.get("HICKERTZ_STAGING_DB_DIR", ROOT / "staging" / ".data"))
    db.mkdir(parents=True, exist_ok=True, mode=0o700)
    postgres = pgserver.get_server(db)
    with psycopg.connect(postgres.get_uri()) as connection:
        connection.execute((ROOT / "auth_schema.sql").read_text())
        connection.execute(
            """CREATE TABLE IF NOT EXISTS staging_account
               (id uuid PRIMARY KEY, email text UNIQUE NOT NULL, state text NOT NULL);
               ALTER TABLE staging_account ADD COLUMN IF NOT EXISTS language text NOT NULL DEFAULT 'German';
               ALTER TABLE staging_account ADD COLUMN IF NOT EXISTS theme text NOT NULL DEFAULT 'Light';
               CREATE TABLE IF NOT EXISTS staging_mail
               (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                email text NOT NULL, token text NOT NULL);"""
        )
        connection.execute(
            "INSERT INTO staging_account (id, email, state) VALUES (%s, %s, 'Unapproved') ON CONFLICT DO NOTHING",
            (ACCOUNT, EMAIL),
        )
    return postgres


class StagingAuth(TeamAuth):
    cookie_name = "__Host-hickertz-staging-session"

    def __init__(self):
        self.postgres = initialize()

    def _connection(self):
        return psycopg.connect(self.postgres.get_uri(), row_factory=dict_row)

    @staticmethod
    def _page(row):
        return {
            "id": str(row["id"]), "archived": False,
            "properties": {
                "Email": {"email": row["email"]},
                "State": {"select": {"name": row["state"]}},
                "Language Preference": {"select": {"name": row["language"]}},
                "Theme Preference": {"select": {"name": row["theme"]}},
            },
        }

    def _find(self, email):
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM staging_account WHERE email=%s", (email,),
            ).fetchone()
        return self._page(row) if row else None

    def _notion(self, method, path, body=None):
        if method != "GET" or path != f"pages/{ACCOUNT}":
            raise ValueError("Unsupported staging account operation")
        return self._find(EMAIL)

    def _set_state(self, page, state):
        with self._connection() as connection:
            connection.execute(
                "UPDATE staging_account SET state=%s WHERE id=%s", (state, page["id"]),
            )

    def save_language_preference(self, page_id, language):
        with self._connection() as connection:
            connection.execute(
                "UPDATE staging_account SET language=%s WHERE id=%s", (language, page_id),
            )

    def save_theme_preference(self, page_id, theme):
        with self._connection() as connection:
            connection.execute(
                "UPDATE staging_account SET theme=%s WHERE id=%s", (theme, page_id),
            )

    def _send_link(self, email, token):
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO staging_mail (email, token) VALUES (%s, %s)", (email, token),
            )

    def current_mail_token(self):
        with self._connection() as connection:
            mail = connection.execute(
                """SELECT m.token, c.reset_hash
                   FROM staging_mail AS m
                   JOIN app_credentials AS c ON c.notion_id=%s AND c.reset_email=m.email
                   WHERE c.reset_expires > now()
                   ORDER BY m.id DESC LIMIT 1""", (ACCOUNT,),
            ).fetchone()
        if mail and _token_hash(mail["token"]) == mail["reset_hash"]:
            return mail["token"]
        return None

    def send_fresh_test_link(self):
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO app_credentials (notion_id) VALUES (%s) ON CONFLICT DO NOTHING", (ACCOUNT,),
            )
            record = self._lock_account(connection, ACCOUNT)
            page = self._find(EMAIL)
            if self._synchronize_lock(connection, page, record) not in SETUP_STATES:
                return
            token = self._issue_token(connection, ACCOUNT, EMAIL)
            connection.execute(
                "INSERT INTO staging_mail (email, token) VALUES (%s, %s)", (EMAIL, token),
            )

    def reconcile(self):
        with self._connection() as connection:
            record = self._lock_account(connection, ACCOUNT)
            if record:
                page = self._find(EMAIL)
                state = self._synchronize_lock(connection, page, record)
                if state in ("Active", "Inactive"):
                    self._update_presence(connection, page)


def staging_gate():
    auth = StagingAuth()
    auth.reconcile()
    st.sidebar.warning(text("Staging · sample articles and test accounts only"))
    if st.sidebar.button(text("Back to sign in"), key="staging_back_to_sign_in"):
        session = st.session_state.get("_team_session")
        if session:
            auth.sign_out(session)
            clear_team_session()
        st.session_state.pop("_password_reset_token", None)
        st.session_state.pop("_register", None)
        st.query_params.pop("reset", None)
        st.rerun()
    with st.sidebar.expander(text("Test mailbox and admin controls")):
        st.write(text("Test account") + f": `{EMAIL}`")
        state = auth._state(auth._find(EMAIL))
        st.write(text("Account state:"), text(state))
        st.caption(text("Approve the test account here after setting its password."))
        token = auth.current_mail_token() if state in (*SETUP_STATES, "Locked") else None
        if token:
            if st.button(text("Open latest test email link")):
                st.session_state["_password_reset_token"] = token
                st.rerun()
        else:
            st.caption(text("No valid test email link."))
            if state in SETUP_STATES and st.button(text("Send a fresh test password link")):
                auth.send_fresh_test_link()
                st.rerun()
        st.button(text("Refresh test mailbox"), on_click=lambda: None)
        if st.button(text("Simulate recovery window expiring")):
            with auth._connection() as connection:
                connection.execute(
                    "UPDATE app_credentials SET reset_expires=now() WHERE reset_hash IS NOT NULL"
                )
            st.rerun()
        if st.button(text("Simulate six idle hours")):
            with auth._connection() as connection:
                connection.execute("UPDATE app_sessions SET expires_at=now()")
            st.rerun()
        if st.button(text("Disable test account")):
            auth._set_state(auth._find(EMAIL), "Disabled")
            st.rerun()
        if st.button(text("Approve or re-enable test account")):
            auth._set_state(auth._find(EMAIL), "Inactive")
            st.session_state.pop("_password_reset_token", None)
            st.session_state.pop("_register", None)
            st.query_params.pop("reset", None)
            st.rerun()
        if st.button(text("Reset all staging data")):
            with auth._connection() as connection:
                connection.execute("DELETE FROM app_credentials")
                connection.execute("DELETE FROM staging_mail")
                connection.execute("UPDATE staging_account SET state='Unapproved', language='German', theme='Light'")
            st.query_params.clear()
            clear_team_session()
            st.rerun()
    _show_login(auth)

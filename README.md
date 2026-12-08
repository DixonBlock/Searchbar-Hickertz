# Hickertz App

## Configure owner sign-in

Use a unique, randomly generated password from your password manager. Run the
following locally with Python 3 to generate the configuration. The password
prompt hides what you type.

```bash
python - <<'PY'
from getpass import getpass
import hashlib
import json
import secrets

username = input("Username: ").strip()
password = getpass("Password: ")
if not 1 <= len(username) <= 256 or not 20 <= len(password) <= 1024:
    raise SystemExit("Use a username of up to 256 characters and a password of 20–1024 characters.")

salt = secrets.token_bytes(16)
password_hash = hashlib.scrypt(
    password.encode(), salt=salt, n=2**17, r=8, p=1, maxmem=256 * 1024**2, dklen=32
)
print("[app_auth]")
print(f"username = {json.dumps(username, ensure_ascii=False)}")
print(f'salt = "{salt.hex()}"')
print(f'password_hash = "{password_hash.hex()}"')
PY
```

Paste the generated configuration into **Streamlit Community Cloud → Manage app
→ Settings → Secrets**. For local development, use `.streamlit/secrets.toml`.
The app requires sign-in before it loads any app data. A missing or invalid
configuration blocks access. Sign-out clears the current session, including its
batch list. A new browser session requires sign-in.

The GitHub repository is public. Files committed there, including
`default_data.csv`, are accessible directly from GitHub.

## Configure team sign-in

Team sign-in uses the private Hickertz **App Access** database. Set each approved
user's **Email** and start their **State** at `Unapproved`. After they set
a password, change their state to `Inactive` or `Active` to approve sign-in. Connect a dedicated
Notion integration with read and update access to App Access. Apply
`auth_schema.sql` once to a persistent PostgreSQL database and give the app
account read and write access to the resulting table.

Add the following section to Streamlit Secrets. Use a transport-encrypted
PostgreSQL connection and an SMTP submission endpoint that supports STARTTLS.
Use relay credentials approved for app-generated messages. For an authorized
relay that authenticates by network, omit the SMTP username and password.

```toml
[team_auth]
app_url = "https://your-app.streamlit.app"
notion_data_source_id = "42fc1061-32a0-8114-9ef7-000b78818979"
notion_token = "REPLACE_IN_STREAMLIT_SECRETS"
database_url = "postgresql://USER:PASSWORD@HOST/DATABASE?sslmode=verify-full"
smtp_host = "smtp.example.com"
smtp_port = 587
smtp_from = "hickertz-app@example.com"
smtp_username = "REPLACE_IN_STREAMLIT_SECRETS"
smtp_password = "REPLACE_IN_STREAMLIT_SECRETS"
```

With this section configured, team authentication replaces the owner sign-in.
First-time users click **No account? Register here.** and choose a password from the
emailed link. Five consecutive failures lock the account and send a reset link.
Links expire after 20 minutes. The app rejects expired links and sets the
account to **Disabled** when it next checks that account.

- **Active** means the account has a signed-in browser session.
- **Inactive** means the account is offline and can sign in.
- **Unapproved** means the user may set up a password after verifying their
  email, and needs administrator approval before signing in.
- **Locked** means five consecutive failures triggered a password reset window.
- **Disabled** means an administrator disabled the account or the recovery
  window expired. An administrator can set the state to **Inactive** to
  restore access. The next check clears the old lock and reset link.

Users can sign in from several browsers. Signing out of the last connected
session sets the account to **Inactive**. A disconnected browser stops counting
as present after two minutes. Each session expires after six hours without app
interaction. Background presence checks do not extend the session.
The team login keeps an opaque session token in a Secure, same-site browser
cookie so refreshing the same app restores sign-in. PostgreSQL enforces the
idle deadline and invalidates the token on sign-out. Serve the app over HTTPS
outside local development. To update Notion when
nobody is using the app, run the reconciliation command every minute from a
scheduled host with the same secrets. Reapply the idempotent
`auth_schema.sql` if upgrading from an earlier version of team authentication.

```bash
python -m team_auth
```


The interface defaults to German. Signed-in team members can switch to
English or back to German using the switch at the top left. The app saves the choice in
the **Language Preference** select property of **App Access**. Its options
are `German` and `English`; an empty preference is treated as German.
The language setting does not translate article fields or CSV contents.


The interface defaults to light mode. Signed-in team members can use the
**Dark mode** switch beside **English**. The app restores their choice on
future sign-ins from the **Theme Preference** select property of **App
Access**. Its options are `Light` and `Dark`; an empty preference is
treated as Light.

## Run isolated staging

From the repository root on a Linux development machine or Codex Cloud:

```bash
python -m venv .venv
.venv/bin/python -m pip install -r staging/requirements.txt
.venv/bin/python -m streamlit run staging/preview.py --server.address=127.0.0.1
```

For a private Codex Cloud HTTP preview, use `--server.address=0.0.0.0
--server.port=3000` with the workspace's authenticated port 3000 preview.
Keep this entry point on a private preview because it exposes test mailbox
and account controls. Use `Searchbar App.py` for the production deployment.

Staging starts its own local PostgreSQL instance automatically and uses the
fake records in `staging/articles.csv`. It reads and writes staging account
state and preferences locally and captures password emails in the test
mailbox. It requires no Notion, email, or production database credentials.
The database directory is ignored by Git and can be overridden with
`HICKERTZ_STAGING_DB_DIR`. Use a directory reserved for staging.

Open the sidebar and expand **Testpostfach und Verwaltung / Test mailbox
and admin controls**. Register with `test@example.com`, open the captured
email, choose a staging-only password, and approve the test account from
the sidebar. The same panel can simulate expiry and reset the staging
account, preferences, sessions, and mailbox for another pass.

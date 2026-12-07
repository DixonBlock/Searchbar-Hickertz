# Hickertz Quick Search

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
user's **Email** and **State** to their email and `Active`. Connect a dedicated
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
First-time users click **Set up my password** and choose a password from the
emailed link. Five consecutive failures lock the account and send a reset link.
Links expire after 20 minutes. The app rejects expired links and updates a
locked account to **Recovery expired** when it next checks that account. For an
immediate status update while nobody is using the app, run the reconciliation
command below every minute from a scheduled host with the same secrets.

**Active** means the account can sign in. Use **Inactive** for disabled or
retired accounts. Signing in or out does not change either state.

An administrator can set a **Locked** or **Recovery expired** account to
**Active** in Notion to restore access.
The next app check resets the attempt count and invalidates the previous
link. This restores access with the existing password. Notion should restrict
who can edit App Access because those editors control sign-in eligibility.

```bash
python -m team_auth
```

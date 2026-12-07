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

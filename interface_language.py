"""Language for interface copy only. Data and exported values are untouched."""

from pathlib import Path

import streamlit as st

GERMAN = {
    "Dark mode": "Dunkelmodus",
    "Sign in": "Anmelden",
    "Sign out": "Abmelden",
    "Username": "Benutzername",
    "Email": "E-Mail-Adresse",
    "Password": "Passwort",
    "New password": "Neues Passwort",
    "Confirm password": "Passwort bestätigen",
    "Set password": "Passwort festlegen",
    "No account? Register here.": "Noch kein Konto? Hier registrieren.",
    "Register": "Registrieren",
    "Send registration link": "Registrierungslink senden",
    "Password requirements": "Passwortanforderungen",
    "Use {min} to {max} characters. Enter the same password in both fields.": (
        "Verwenden Sie {min} bis {max} Zeichen. Geben Sie in beide Felder dasselbe Passwort ein."
    ),
    "Enter matching passwords of at least {min} characters.": (
        "Geben Sie in beide Felder dasselbe Passwort mit mindestens {min} Zeichen ein."
    ),
    "Approval is required for new accounts.": "Neue Konten müssen vor der Anmeldung freigegeben werden.",
    "Approve the test account here after setting its password.": (
        "Geben Sie das Testkonto hier frei, nachdem Sie das Passwort festgelegt haben."
    ),
    "Set your Hickertz App password": "Passwort für die Hickertz App festlegen",
    "Use this link within 20 minutes to set a new password:": (
        "Verwenden Sie diesen Link innerhalb von 20 Minuten, um ein neues Passwort festzulegen:"
    ),
    "If you did not request this, contact your Hickertz app administrator.": (
        "Falls Sie dies nicht angefordert haben, wenden Sie sich an die Hickertz-App-Administration."
    ),
    "Active": "Aktiv",
    "Inactive": "Inaktiv",
    "Locked": "Gesperrt",
    "Disabled": "Deaktiviert",
    "Unapproved": "Nicht freigegeben",
    "Back to sign in": "Zurück zur Anmeldung",
    "Invalid username or password.": "Benutzername oder Passwort ist falsch.",
    "This link is invalid or expired. Contact the app administrator.": (
        "Dieser Link ist ungültig oder abgelaufen. Wenden Sie sich an die App-Administration."
    ),
    "Password set. An administrator must approve your account before you can sign in.": (
        "Passwort gespeichert. Die App-Administration muss Ihr Konto vor der Anmeldung freigeben."
    ),
    "Password set. You can now sign in.": "Passwort gespeichert. Sie können sich jetzt anmelden.",
    "If the account is eligible, you'll receive a setup link by email.": (
        "Wenn das Konto für die Einrichtung berechtigt ist, erhalten Sie einen Link per E-Mail."
    ),
    "Sign-in failed. Check your email and password or contact the app administrator.": (
        "Anmeldung fehlgeschlagen. Prüfen Sie Ihre E-Mail-Adresse und Ihr Passwort "
        "oder wenden Sie sich an die App-Administration."
    ),
    "Sign-in is temporarily unavailable. Contact the app administrator for help.": (
        "Die Anmeldung ist vorübergehend nicht verfügbar. Wenden Sie sich an die App-Administration."
    ),
    "Sign-in is unavailable. The app owner needs to configure access.": (
        "Die Anmeldung ist nicht verfügbar. Die App-Administration muss den Zugang einrichten."
    ),
    "Data Source": "Datenquelle",
    "Upload CSV or Excel": "CSV- oder Excel-Datei hochladen",
    "Excel sheet name (optional)": "Name des Excel-Tabellenblatts (optional)",
    "Upload a file or include default_data.csv in the repo root.": (
        "Laden Sie eine Datei hoch oder legen Sie default_data.csv im Hauptverzeichnis ab."
    ),
    "Rows loaded: {count:,}": "Geladene Zeilen: {count:,}",
    "Columns to search": "Zu durchsuchende Spalten",
    "Search": "Suchen",
    "Results": "Ergebnisse",
    "Batch List": "Sammelliste",
    "No items added": "Keine Artikel hinzugefügt",
    "Delete Selected": "Auswahl löschen",
    "Clear Batch": "Liste leeren",
    "Rows:": "Zeilen:",
    "Download CSV for Excel": "CSV für Excel herunterladen",
    "Staging · sample articles and test accounts only": "Testumgebung · nur Beispielartikel und Testkonten",
    "Test mailbox and admin controls": "Testpostfach und Verwaltung",
    "Test account": "Testkonto",
    "Account state:": "Kontostatus:",
    "Open latest test email link": "Link aus der letzten Test-E-Mail öffnen",
    "Refresh test mailbox": "Testpostfach aktualisieren",
    "No valid test email link.": "Kein gültiger Link im Testpostfach.",
    "Send a fresh test password link": "Neuen Test-Passwortlink senden",
    "Simulate recovery window expiring": "Ablauf des Wiederherstellungslinks simulieren",
    "Simulate six idle hours": "Sechs Stunden ohne Aktivität simulieren",
    "Disable test account": "Testkonto deaktivieren",
    "Approve or re-enable test account": "Testkonto freigeben oder reaktivieren",
    "Reset all staging data": "Alle Testdaten zurücksetzen",
}


def current_language():
    return st.session_state.get("_interface_language", "German")


def text(english):
    return GERMAN.get(english, english) if current_language() == "German" else english


def current_theme():
    return st.session_state.get("_interface_theme", "Light")


def _preference_switch(label, preference, off, on, save):
    state_key = f"_interface_{preference}"
    widget_key = f"interface_{preference}_toggle"
    requested_key = f"_requested_{preference}"
    requested = st.session_state.pop(requested_key, None)
    if requested is not None and requested != st.session_state.get(state_key, off):
        if save is not None:
            save(requested)
        st.session_state[state_key] = requested

    st.session_state[widget_key] = st.session_state.get(state_key, off) == on

    def request_preference():
        st.session_state[requested_key] = on if st.session_state[widget_key] else off

    st.toggle(label, key=widget_key, on_change=request_preference)


def interface_switches(save_language=None, save_theme=None):
    with st.container(horizontal=True, gap="medium", key="preference_switches"):
        _preference_switch("English", "language", "German", "English", save_language)
        _preference_switch(text("Dark mode"), "theme", "Light", "Dark", save_theme)
    css = (
        (Path(__file__).parent / "assets" / "dark-theme.css").read_text(encoding="utf-8")
        if current_theme() == "Dark"
        else '[data-testid="stApp"] { color-scheme: light; }'
    )
    st.html(f"<style>{css}</style>")

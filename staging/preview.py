"""Run the Hickertz App with isolated staging data and a test mailbox."""

from pathlib import Path
from runpy import run_path

run_path(str(Path(__file__).resolve().parents[1] / "Searchbar App.py"), run_name="hickertz_staging")

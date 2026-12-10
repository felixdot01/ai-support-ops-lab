"""Public demo of the Lab 9 dashboard on Streamlit Community Cloud: synthetic data only.

Entry point for share.streamlit.io (main file: analytics/streamlit_app.py; Python 3.12; dependencies from
analytics/requirements.txt next to it). It generates the seeded synthetic load (150 conversations, the same as
docs/lab-09-voc-report.md) in a temporary folder once per server start, then draws the dashboard on it. No secret,
no connection to the VPS, Chatwoot or Anthropic, and no real event file is ever read.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "agent")]  # the agent package holds the events schema and SLA rules

from hefstai_analytics import dashboard, synthetic  # noqa: E402


@st.cache_resource
def synthetic_events() -> str:
    path = Path(tempfile.mkdtemp(prefix="hefstai-demo-")) / "events-synthetic.sqlite3"
    synthetic.generate(path)
    return str(path)


dashboard.main(synthetic_events())

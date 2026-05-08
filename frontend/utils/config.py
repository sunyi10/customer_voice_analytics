from __future__ import annotations

import os

import streamlit as st


def _get_api_base_url() -> str:
    env_value = os.getenv("API_BASE_URL")
    if env_value:
        return env_value
    try:
        return str(st.secrets["API_BASE_URL"])
    except Exception:
        return "http://127.0.0.1:8000"


API_BASE_URL = _get_api_base_url()

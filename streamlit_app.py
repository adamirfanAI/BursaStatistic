"""Streamlit UI for Bursa Malaysia data extraction tool."""

from __future__ import annotations

import os
import re

import requests
import streamlit as st

from bursa_pdf import (
    download_trade_statistic_pdf_with_path,
    open_file_with_default_app,
    trading_value_for_month_year,
    user_downloads_dir,
)

_PERIOD_RE = re.compile(r"^\s*(0?[1-9]|1[0-2])\s*/\s*(20\d{2})\s*$")


def _parse_period(text: str) -> tuple[int, int] | None:
    m = _PERIOD_RE.match(text.strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def _bridge_base_url() -> str:
    return os.getenv("LOCAL_FETCH_SERVICE_URL", "").strip().rstrip("/")


def _bridge_trading_value(period: str) -> tuple[bool, str]:
    base = _bridge_base_url()
    if not base:
        return False, "Bridge URL is not configured."
    try:
        r = requests.post(
            f"{base}/api/trading-value",
            json={"period": period},
            timeout=180,
        )
        data = r.json()
        return bool(data.get("ok")), str(data.get("message", "Unknown response"))
    except Exception:
        return False, "Cannot reach local fetch bridge."


def _bridge_trade_statistic_pdf() -> tuple[bool, str, bytes | None, str | None]:
    base = _bridge_base_url()
    if not base:
        return False, "Bridge URL is not configured.", None, None
    try:
        r = requests.get(f"{base}/api/trade-statistic-pdf", timeout=240)
        if r.status_code != 200:
            try:
                data = r.json()
                return False, str(data.get("message", "Bridge request failed.")), None, None
            except Exception:
                return False, "Bridge request failed.", None, None
        if not r.content.startswith(b"%PDF"):
            return False, "Bridge returned non-PDF content.", None, None
        cd = r.headers.get("content-disposition", "")
        filename = "trade_statistic.pdf"
        m = re.search(r'filename="([^"]+)"', cd)
        if m:
            filename = m.group(1)
        return True, "PDF ready.", r.content, filename
    except Exception:
        return False, "Cannot reach local fetch bridge.", None, None


st.set_page_config(page_title="Bursa Malaysia Data Tool", page_icon="📈", layout="centered")
st.title("Bursa Malaysia Data Tool")
st.caption("Broker ranking trading value extractor + trade statistic guidance")
bridge_url = _bridge_base_url()
if bridge_url:
    st.info(f"Bridge mode enabled: {bridge_url}")

period = st.text_input("Enter date (MM/YYYY)", placeholder="06/2025")

col1, col2 = st.columns(2)

with col1:
    if st.button("Trading Value", use_container_width=True):
        parsed = _parse_period(period)
        if not parsed:
            st.error("Enter date as MM/YYYY (e.g. 06/2025).")
        else:
            with st.spinner("Retrieving monthly broker ranking PDF..."):
                if bridge_url:
                    ok, message = _bridge_trading_value(period.strip())
                else:
                    month, year = parsed
                    ok, message = trading_value_for_month_year(month, year)
            if ok:
                st.success(message)
            else:
                st.error(message)

with col2:
    if st.button("Trade Statistic", use_container_width=True):
        with st.spinner("Downloading Trade Statistic PDFs..."):
            if bridge_url:
                ok, message, pdf_bytes, filename = _bridge_trade_statistic_pdf()
                path = None
            else:
                ok, message, path = download_trade_statistic_pdf_with_path(
                    target_dir=str(user_downloads_dir())
                )
                pdf_bytes = None
                filename = None
        if ok:
            if bridge_url and pdf_bytes and filename:
                st.success("PDF fetched from local bridge.")
                st.download_button(
                    "Download Trade Statistic PDF",
                    data=pdf_bytes,
                    file_name=filename,
                    mime="application/pdf",
                    use_container_width=True,
                )
            else:
                st.success(message)
                if path:
                    opened, open_msg = open_file_with_default_app(path)
                    if not opened:
                        st.info(open_msg)
        else:
            st.error(message)

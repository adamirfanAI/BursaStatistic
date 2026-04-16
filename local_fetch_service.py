"""Local bridge service for Bursa data fetch (run on your own machine)."""

from __future__ import annotations

import io
import re

from flask import Flask, jsonify, request, send_file

from bursa_pdf import fetch_trade_statistic_pdf, trading_value_for_month_year

app = Flask(__name__)

_PERIOD_RE = re.compile(r"^\s*(0?[1-9]|1[0-2])\s*/\s*(20\d{2})\s*$")


def _parse_period(text: str) -> tuple[int, int] | None:
    m = _PERIOD_RE.match(text.strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


@app.get("/health")
def health():
    return jsonify({"ok": True})


@app.post("/api/trading-value")
def api_trading_value():
    payload = request.get_json(silent=True) or {}
    raw = (payload.get("period") or "").strip()
    parsed = _parse_period(raw)
    if not parsed:
        return jsonify({"ok": False, "message": "Enter date as MM/YYYY (e.g. 06/2025)."}), 400
    month, year = parsed
    ok, message = trading_value_for_month_year(month, year)
    return jsonify({"ok": ok, "message": message})


@app.get("/api/trade-statistic-pdf")
def api_trade_statistic_pdf():
    ok, message, filename, pdf_bytes = fetch_trade_statistic_pdf()
    if not ok or not filename or not pdf_bytes:
        return jsonify({"ok": False, "message": message}), 502
    return send_file(
        io.BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=filename,
    )


if __name__ == "__main__":
    app.run(debug=False, use_reloader=False, host="127.0.0.1", port=5051)

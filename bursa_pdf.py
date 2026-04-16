"""Fetch broker ranking PDFs from Bursa Malaysia and extract total trading value."""

from __future__ import annotations

import io
import os
import platform
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import unquote, urljoin, urlparse

import cloudscraper
import pdfplumber

BROKER_RANKING_URL = (
    "https://www.bursamalaysia.com/trade/trading_resources/brokers_for_equities/broker_ranking"
)
TRADE_STATISTIC_SECURITIES_URL = (
    "https://www.bursamalaysia.com/market_information/market_statistic/securities"
)
BASE = "https://www.bursamalaysia.com"

# One alternation: longer month names before shorter abbreviations (sept before sep).
_MONTH_WORD = (
    r"(?i)(?<![a-z])(january|february|march|april|may|june|july|august|september|"
    r"october|november|december|sept|jan|feb|mar|apr|jun|jul|aug|sep|oct|nov|dec)(?![a-z])"
)
_TOKEN_TO_MONTH = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "sept": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}


def _basename(url: str) -> str:
    return url.split("/")[-1].split("?")[0]


def parse_month_year_from_filename(filename: str) -> Optional[Tuple[int, int]]:
    base = _basename(filename).lower()
    m = re.search(_MONTH_WORD, base)
    if not m:
        glued = re.search(
            r"(?i)(jan|feb|mar|apr|may|jun|jul|aug|sept|sep|oct|nov|dec)(20[0-2]\d|203\d)",
            base,
        )
        if not glued:
            return None
        abbr = glued.group(1).lower()
        month = _TOKEN_TO_MONTH.get(abbr)
        if not month:
            return None
        return month, int(glued.group(2))
    token = m.group(1).lower()
    month = _TOKEN_TO_MONTH.get(token)
    if not month:
        return None
    tail = base[m.end() :]
    ym = re.search(r"(20[0-2]\d|203\d)", tail)
    if not ym:
        ym = re.search(r"(20[0-2]\d|203\d)", base)
    if not ym:
        return None
    return month, int(ym.group(1))


def _abs_url(href: str) -> str:
    return urljoin(BASE + "/", href.lstrip("/"))


def _sanitize_filename(name: str) -> str:
    clean = re.sub(r'[<>:"/\\|?*]+', "_", name).strip().strip(".")
    if not clean:
        clean = "report.pdf"
    if not clean.lower().endswith(".pdf"):
        clean += ".pdf"
    return clean


def _filename_from_url(pdf_url: str, index: int) -> str:
    parsed = urlparse(pdf_url)
    base = unquote(os.path.basename(parsed.path))
    if not base:
        base = f"report_{index}.pdf"
    return _sanitize_filename(base)


def _is_cloudflare_block(response) -> bool:
    status = getattr(response, "status_code", 0) or 0
    headers = {k.lower(): str(v).lower() for k, v in getattr(response, "headers", {}).items()}
    text = (getattr(response, "text", "") or "")[:3000].lower()
    if status in (403, 429, 503):
        if "cf-mitigated" in headers:
            return True
        if "cloudflare" in headers.get("server", ""):
            return True
        if "cloudflare" in text or "attention required" in text:
            return True
    return False


def _access_error_message(exc: Exception | None = None, response=None) -> str:
    if response is not None and _is_cloudflare_block(response):
        return "Source website blocked access from this deployment server. Try running locally."
    if response is not None and getattr(response, "status_code", 0) in (403, 429):
        return "Source website blocked access from this deployment server. Try running locally."
    if exc is not None:
        msg = str(exc).lower()
        if "ssl" in msg or "certificate" in msg:
            return "SSL/network error while connecting to Bursa from this server."
        if "name resolution" in msg or "nodename" in msg or "dns" in msg:
            return "Network DNS error from deployment server."
    return "Unable to access Bursa website from this environment."


def _default_trade_statistic_dir() -> Path:
    return Path(tempfile.gettempdir()) / "bursa_downloads" / "trade_statistic"


def user_downloads_dir() -> Path:
    """Best-effort user Downloads directory."""
    return Path.home() / "Downloads"


def open_file_with_default_app(path: Path) -> Tuple[bool, str]:
    """
    Open a local file using the OS default application.
    Returns (ok, message).
    """
    try:
        system = platform.system().lower()
        if system.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif system == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True, "Opened PDF."
    except Exception:
        return False, "PDF downloaded, but auto-open is not available in this environment."


def list_ranking_pdf_hrefs(scraper: cloudscraper.CloudScraper) -> list[str]:
    r = scraper.get(BROKER_RANKING_URL, timeout=90)
    r.raise_for_status()
    hrefs = re.findall(r'href=["\']([^"\']+\.pdf[^"\']*)["\']', r.text, re.I)
    out: list[str] = []
    seen = set()
    for h in hrefs:
        u = _abs_url(h)
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def list_pdf_hrefs_from_page(scraper: cloudscraper.CloudScraper, page_url: str) -> list[str]:
    r = scraper.get(page_url, timeout=90)
    r.raise_for_status()
    hrefs = re.findall(r'href=["\']([^"\']+\.pdf[^"\']*)["\']', r.text, re.I)
    out: list[str] = []
    seen = set()
    for h in hrefs:
        u = _abs_url(h)
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def find_pdf_url_for_month(
    scraper: cloudscraper.CloudScraper, month: int, year: int
) -> Optional[str]:
    for href in list_ranking_pdf_hrefs(scraper):
        parsed = parse_month_year_from_filename(href)
        if parsed == (month, year):
            return href
    return None


def extract_total_trading_value_rm(pdf_bytes: bytes) -> Optional[str]:
    """Read first table on first page; return formatted RM string for total trading value."""
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        if not pdf.pages:
            return None
        tables = pdf.pages[0].extract_tables() or []
        if not tables:
            return None
        table = tables[0]
        for row in table:
            if not row:
                continue
            cells = [("" if c is None else str(c)).strip() for c in row]
            if len(cells) < 5:
                continue
            if cells[1].upper() == "TOTAL" or cells[1].upper().startswith("TOTAL"):
                raw = cells[4].replace(",", "").strip()
                try:
                    val = float(raw)
                except ValueError:
                    return None
                return f"RM {val:,.0f}"
        return None


def trading_value_for_month_year(month: int, year: int) -> Tuple[bool, str]:
    """
    Returns (ok, message).
    ok True: message is the display line with value.
    ok False: message is error or 'Files not ready'.
    """
    scraper = cloudscraper.create_scraper()
    try:
        url = find_pdf_url_for_month(scraper, month, year)
    except Exception as exc:
        return False, _access_error_message(exc=exc, response=getattr(exc, "response", None))
    if not url:
        return False, "Files not ready"
    try:
        pr = scraper.get(url, timeout=120)
        if _is_cloudflare_block(pr) or pr.status_code in (403, 429):
            return False, _access_error_message(response=pr)
        if pr.status_code != 200 or not pr.content.startswith(b"%PDF"):
            return False, "Files not ready"
    except Exception as exc:
        return False, _access_error_message(exc=exc, response=getattr(exc, "response", None))
    try:
        value = extract_total_trading_value_rm(pr.content)
    except Exception:
        return False, "Files not ready"
    if not value:
        return False, "Files not ready"
    mm = f"{month:02d}"
    return True, f"Trading Value for {mm}/{year}: {value}"


def _extract_trade_participation_pdf_url(html: str) -> Optional[str]:
    """Find the PDF URL for 'Trading Participation by Category of Investors'."""
    target = "trading participation by category of investors"
    for m in re.finditer(
        r'<a[^>]*href=["\']([^"\']+\.pdf[^"\']*)["\'][^>]*>([\s\S]*?)</a>',
        html,
        re.I,
    ):
        inner_html = m.group(2)
        text = re.sub(r"<[^>]+>", " ", inner_html)
        text = re.sub(r"\s+", " ", text).strip().lower()
        if target in text:
            return _abs_url(m.group(1))
    return None


def download_trade_statistic_pdf_with_path(
    target_dir: str | None = None,
) -> Tuple[bool, str, Optional[Path]]:
    """
    Download only the PDF from the 'Trading Participation by Category of Investors' card.
    Ensures the output folder contains only this single PDF.
    """
    ok, message, filename, pdf_bytes = fetch_trade_statistic_pdf()
    if not ok or not filename or not pdf_bytes:
        return False, message, None

    out_dir = Path(target_dir) if target_dir else _default_trade_statistic_dir()
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False, "Cannot create download folder on deployment server.", None
    for old in out_dir.glob("*.pdf"):
        try:
            old.unlink()
        except OSError:
            pass

    path = out_dir / filename
    try:
        path.write_bytes(pdf_bytes)
    except OSError:
        return False, "Cannot write PDF file on deployment server.", None
    return True, f"Downloaded 1 PDF file to {path.resolve()}", path


def fetch_trade_statistic_pdf() -> Tuple[bool, str, Optional[str], Optional[bytes]]:
    """
    Fetch only the 'Trading Participation by Category of Investors' PDF in memory.
    Returns (ok, message, filename, pdf_bytes).
    """
    scraper = cloudscraper.create_scraper()
    try:
        page = scraper.get(TRADE_STATISTIC_SECURITIES_URL, timeout=90)
        if _is_cloudflare_block(page) or page.status_code in (403, 429):
            return False, _access_error_message(response=page), None, None
        page.raise_for_status()
    except Exception as exc:
        return (
            False,
            _access_error_message(exc=exc, response=getattr(exc, "response", None)),
            None,
            None,
        )

    pdf_url = _extract_trade_participation_pdf_url(page.text)
    if not pdf_url:
        return False, "Files not ready", None, None

    try:
        r = scraper.get(pdf_url, timeout=120)
        if _is_cloudflare_block(r) or r.status_code in (403, 429):
            return False, _access_error_message(response=r), None, None
        if r.status_code != 200 or not r.content.startswith(b"%PDF"):
            return False, "Files not ready", None, None
    except Exception as exc:
        return (
            False,
            _access_error_message(exc=exc, response=getattr(exc, "response", None)),
            None,
            None,
        )

    filename = _filename_from_url(pdf_url, 1)
    return True, "Fetched PDF.", filename, r.content


def download_trade_statistic_pdf(
    target_dir: str | None = None,
) -> Tuple[bool, str]:
    ok, message, _ = download_trade_statistic_pdf_with_path(target_dir=target_dir)
    return ok, message

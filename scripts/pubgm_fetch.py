#!/usr/bin/env python3
"""Fetch and parse ongoing global PUBG Mobile tournaments & standings from Liquipedia."""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import os
import re
import signal
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

API_ENDPOINT = "https://liquipedia.net/pubgmobile/api.php"
LIQUIPEDIA_ORIGIN = "https://liquipedia.net"
USER_AGENT = "OmarchyPubgmPlugin/1.0 (https://omarchy.org; local desktop widget)"
HTTP_TIMEOUT_SEC = 10
MAX_FETCH_DEADLINE_SEC = 18
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_DECODED_BYTES = 6 * 1024 * 1024
READ_CHUNK_BYTES = 32768

LIST_CACHE_TTL_SEC = 600
STANDINGS_CACHE_TTL_SEC = 300
MIN_LIVE_INTERVAL_SEC = 10

MAX_TOURNAMENTS = 30
MAX_STAGES = 12
MAX_ROWS = 32
MAX_PARTICIPANTS = 48
MAX_ROSTER_MEMBERS = 10
ROSTER_SCHEMA_VERSION = 2

SLUG_RE = re.compile(r"^[A-Za-z0-9_./%()-]{1,180}$")
ICON_PATH_RE = re.compile(r"^/commons/images/[A-Za-z0-9_./%()-]{1,220}\.(?:png|jpe?g|webp)$", re.I)
TAG_RE = re.compile(r"<[^>]*>")
CTRL_OR_ANGLE_RE = re.compile(r"[\x00-\x1f\x7f<>]")
WS_RE = re.compile(r"\s+")

TIER_ORDER = {"S": 0, "A": 1, "B": 2, "C": 3, "D": 4}
PHASE_ORDER = {"ongoing": 0, "upcoming": 1, "completed": 2}


def clean_text(value: Any, max_len: int = 80) -> str:
    """Normalize whitespace, strip control/markup angle chars, and bound length."""
    if value is None:
        return ""
    text = html_lib.unescape(str(value))
    text = TAG_RE.sub("", text)
    text = CTRL_OR_ANGLE_RE.sub("", text)
    text = WS_RE.sub(" ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text


def validate_slug(slug: str) -> str:
    """Validate and normalize a Liquipedia wiki page slug."""
    s = str(slug or "").strip()
    if not s or s.startswith("/") or ".." in s or "?" in s or "#" in s:
        raise ValueError("Invalid tournament page slug")
    if not SLUG_RE.match(s):
        raise ValueError("Unsupported characters in tournament page slug")
    return s


def validate_icon_url(src: str | None) -> str:
    """Allow only Liquipedia /commons/images/ raster icons (PNG/JPG/WEBP)."""
    path = str(src or "").strip()
    if not path or ".." in path or "?" in path or "#" in path:
        return ""
    if not ICON_PATH_RE.match(path):
        return ""
    return LIQUIPEDIA_ORIGIN + path


def parse_int_or_dash(text: str) -> int | None:
    """Parse a bounded non-negative integer from cell text, else None."""
    cleaned = clean_text(text, 16)
    if not cleaned or cleaned in {"-", "—", "TBD", "N/A"}:
        return None
    digits = re.sub(r"[^0-9]", "", cleaned)
    if not digits:
        return None
    val = int(digits)
    return min(val, 99999)


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    path = Path(base) / "omarchy" / "mush.pubgm"
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_cache(path: Path) -> dict[str, Any] | None:
    try:
        if not path.is_file():
            return None
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except Exception:
        return None
    return None


def write_cache(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        tmp.replace(path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass


def last_network_ts(cdir: Path) -> float:
    stamp = cdir / "last_fetch.ts"
    try:
        return float(stamp.read_text(encoding="utf-8").strip())
    except Exception:
        return 0.0


def record_network_ts(cdir: Path, ts: float) -> None:
    stamp = cdir / "last_fetch.ts"
    try:
        stamp.write_text(f"{ts:.3f}", encoding="utf-8")
    except Exception:
        pass


class _FetchDeadlineExceeded(Exception):
    """Internal exception raised when the overall wall-clock deadline expires."""


def _set_socket_timeout(resp: Any, seconds: float) -> None:
    """Best-effort tighten underlying socket timeout to match remaining deadline."""
    try:
        sock = resp.fp.raw._sock
        if sock is not None:
            sock.settimeout(max(0.1, seconds))
    except Exception:
        pass


def _read_single_chunk(resp: Any, max_bytes: int) -> bytes:
    """Read at most one underlying socket buffer when read1 is available."""
    read1 = getattr(resp, "read1", None)
    if callable(read1):
        return read1(max_bytes)
    return resp.read(max_bytes)


def read_bounded_response(
    resp: Any,
    deadline: float,
    max_wire_bytes: int = MAX_RESPONSE_BYTES,
    max_decoded_bytes: int = MAX_DECODED_BYTES,
) -> bytes:
    """Stream response with compressed cap, decoded cap, and overall deadline."""
    encoding = ""
    try:
        encoding = (resp.headers.get("Content-Encoding") or "").lower()
    except Exception:
        encoding = ""

    wire_total = 0
    decoded_total = 0
    decoded_chunks: list[bytes] = []
    decomp: Any = None
    is_gzip: bool | None = True if "gzip" in encoding else None

    while True:
        remaining_time = deadline - time.monotonic()
        if remaining_time <= 0:
            raise TimeoutError("Fetch exceeded overall deadline")
        _set_socket_timeout(resp, min(HTTP_TIMEOUT_SEC, remaining_time))

        chunk = _read_single_chunk(resp, READ_CHUNK_BYTES)
        if time.monotonic() > deadline:
            raise TimeoutError("Fetch exceeded overall deadline")
        if not chunk:
            break

        wire_total += len(chunk)
        if wire_total > max_wire_bytes:
            raise ValueError("Compressed response exceeded maximum allowed size")

        if is_gzip is None:
            is_gzip = chunk[:2] == b"\x1f\x8b"

        if is_gzip:
            if decomp is None:
                decomp = zlib.decompressobj(16 + zlib.MAX_WBITS)
            remaining_decoded = max_decoded_bytes - decoded_total
            part = decomp.decompress(chunk, max_length=remaining_decoded + 1)
            if len(part) > remaining_decoded or (not decomp.eof and len(decomp.unconsumed_tail) > 0):
                raise ValueError("Decoded response exceeded maximum allowed size")
            if part:
                decoded_total += len(part)
                decoded_chunks.append(part)
        else:
            decoded_total += len(chunk)
            if decoded_total > max_decoded_bytes:
                raise ValueError("Decoded response exceeded maximum allowed size")
            decoded_chunks.append(chunk)

    if is_gzip and decomp is not None:
        remaining_decoded = max_decoded_bytes - decoded_total
        tail = decomp.flush(remaining_decoded + 1)
        if len(tail) > remaining_decoded:
            raise ValueError("Decoded response exceeded maximum allowed size")
        if tail:
            decoded_chunks.append(tail)

    return b"".join(decoded_chunks)


def run_with_wall_deadline(deadline_sec: float, fn: Any) -> Any:
    """Execute fn under a hard wall-clock alarm watchdog on the main thread."""
    if threading.current_thread() is not threading.main_thread():
        return fn(time.monotonic() + deadline_sec)

    def _on_alarm(_signum: int, _frame: Any) -> None:
        raise _FetchDeadlineExceeded("Fetch exceeded overall deadline")

    old_handler = signal.signal(signal.SIGALRM, _on_alarm)
    signal.setitimer(signal.ITIMER_REAL, max(0.01, float(deadline_sec)))
    try:
        return fn(time.monotonic() + deadline_sec)
    except _FetchDeadlineExceeded as exc:
        raise TimeoutError("Fetch exceeded overall deadline") from exc
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old_handler)


def fetch_parsed_html(page: str, deadline_sec: float = MAX_FETCH_DEADLINE_SEC) -> str:
    """Fetch parsed MediaWiki HTML from the fixed Liquipedia PUBG Mobile endpoint."""
    slug = validate_slug(page)
    query = urllib.parse.urlencode(
        {
            "action": "parse",
            "page": urllib.parse.unquote(slug),
            "prop": "text",
            "format": "json",
        }
    )
    url = f"{API_ENDPOINT}?{query}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Encoding": "gzip",
            "Accept": "application/json",
        },
    )

    def _do_fetch(deadline: float) -> bytes:
        with urllib.request.urlopen(req, timeout=min(HTTP_TIMEOUT_SEC, deadline_sec)) as resp:
            return read_bounded_response(resp, deadline=deadline)

    raw = run_with_wall_deadline(deadline_sec, _do_fetch)
    data = json.loads(raw.decode("utf-8", errors="replace"))
    if "error" in data:
        info = data["error"].get("info") if isinstance(data["error"], dict) else "API error"
        raise ValueError(clean_text(info, 120))
    html = data.get("parse", {}).get("text", {}).get("*", "")
    if not isinstance(html, str) or not html:
        raise ValueError("Empty parsed page response")
    return html_lib.unescape(html)


class MainPageTickerParser(HTMLParser):
    """Extract Ongoing, Upcoming, and Completed tournaments from Liquipedia Main_Page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tournaments: list[dict[str, Any]] = []
        self.seen_pages: set[str] = set()
        self._phase: str = ""
        self._phase_depth: int = 0
        self._div_depth: int = 0
        self._in_li: bool = False
        self._item: dict[str, Any] = {}
        self._capture: str = ""
        self._capture_depth: int = 0
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        cls = attr.get("class") or ""

        if tag == "div":
            self._div_depth += 1
            storage_key = attr.get("data-collapsible-storage-key") or ""
            if storage_key.startswith("tournaments-ticker-"):
                phase = storage_key.replace("tournaments-ticker-", "")
                if phase in PHASE_ORDER:
                    self._phase = phase
                    self._phase_depth = self._div_depth

            if self._in_li:
                filter_group = attr.get("data-filter-group") or ""
                if filter_group == "tournamentsticker-game":
                    self._item["game"] = clean_text(attr.get("data-filter-category") or "pubgm", 16).lower()
                elif "label--tier" in cls:
                    self._start_capture("tier")
                    return

        if self._phase and tag == "li":
            self._in_li = True
            self._item = {
                "phase": self._phase,
                "game": "pubgm",
                "tier": "",
                "page": "",
                "name": "",
                "prize": "",
                "date": "",
            }

        if not self._in_li:
            return

        if tag == "span":
            if "tournaments-list-item__name" in cls:
                self._start_capture("name")
                return
            elif "tournaments-list-item__prizepool" in cls:
                self._start_capture("prize")
                return
            elif "tournaments-list-item__date" in cls:
                self._start_capture("date")
                return

        if tag == "a" and self._capture == "name" and not self._item.get("page"):
            href = attr.get("href") or ""
            if href.startswith("/pubgmobile/"):
                raw_page = href[len("/pubgmobile/") :]
                try:
                    self._item["page"] = validate_slug(raw_page)
                except ValueError:
                    pass

        if self._capture and tag in {"div", "span"}:
            self._capture_depth += 1

    def _start_capture(self, kind: str) -> None:
        if not self._capture:
            self._capture = kind
            self._capture_depth = 0
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._capture:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._capture and tag in {"div", "span"}:
            if self._capture_depth > 0:
                self._capture_depth -= 1
            else:
                val = clean_text("".join(self._buf), 80 if self._capture == "name" else 32)
                if self._capture == "tier":
                    val = val.upper()[:1]
                self._item[self._capture] = val
                self._capture = ""
                self._buf = []

        if tag == "li" and self._in_li:
            self._in_li = False
            page = self._item.get("page", "")
            name = self._item.get("name", "")
            if page and name and page not in self.seen_pages and len(self.tournaments) < MAX_TOURNAMENTS:
                self.seen_pages.add(page)
                self.tournaments.append(self._item)
            self._item = {}

        if tag == "div":
            if self._phase and self._div_depth == self._phase_depth:
                self._phase = ""
                self._phase_depth = 0
            self._div_depth = max(0, self._div_depth - 1)


def parse_main_page_tournaments(html: str) -> list[dict[str, Any]]:
    parser = MainPageTickerParser()
    parser.feed(html)
    items = parser.tournaments
    items.sort(
        key=lambda t: (
            PHASE_ORDER.get(t.get("phase", ""), 9),
            TIER_ORDER.get(t.get("tier", ""), 9),
        )
    )
    return items


class TournamentPageParser(HTMLParser):
    """Extract infobox, participants (with logos/flags), and standings tables."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title: str = ""
        self.infobox: dict[str, str] = {}
        self.participants: list[dict[str, str]] = []
        self._seen_participants: set[str] = set()
        self.stages: list[dict[str, Any]] = []
        self.panel_stages: list[dict[str, Any]] = []

        self._div_depth: int = 0
        self._in_heading: bool = False
        self._heading_buf: list[str] = []
        self._last_heading: str = ""

        # Infobox state
        self._in_infobox: bool = False
        self._infobox_depth: int = 0
        self._in_ib_header: bool = False
        self._ib_header_depth: int = 0
        self._ib_header_buf: list[str] = []
        self._in_ib_desc: bool = False
        self._ib_desc_buf: list[str] = []
        self._pending_ib_key: str = ""
        self._in_ib_val: bool = False
        self._ib_val_depth: int = 0
        self._ib_val_buf: list[str] = []
        self._skip_ib_buttons: int = 0

        # Participants card state (entire team-participant-card + compact + roster)
        self._in_card_root: bool = False
        self._card_root_depth: int = 0
        self._in_pcard: bool = False
        self._pcard_depth: int = 0
        self._pcard_name: str = ""
        self._pcard_wiki: str = ""
        self._pcard_icon: str = ""
        self._pcard_icon_dark: str = ""
        self._pcard_icon_light: str = ""
        self._pcard_qualifier: str = ""
        self._pcard_roster: list[dict[str, str]] = []
        self._in_pcard_name: bool = False
        self._pcard_name_buf: list[str] = []
        self._in_qual_details: bool = False
        self._qual_details_depth: int = 0
        self._qual_details_buf: list[str] = []
        self._roster_area: str = ""
        self._roster_area_depth: int = 0
        self._in_member: bool = False
        self._member_depth: int = 0
        self._member_name: str = ""
        self._member_flag: str = ""
        self._member_country: str = ""
        self._member_role: str = ""
        self._in_member_name: bool = False
        self._member_name_buf: list[str] = []
        self._in_member_role: bool = False
        self._member_role_depth: int = 0
        self._member_role_buf: list[str] = []
        self._icon_mode: str = ""
        self._icon_span_depth: int = 0

        # standings-ffa state
        self._in_ffa: bool = False
        self._ffa_depth: int = 0
        self._ffa_title: str = ""
        self._in_ffa_title: bool = False
        self._ffa_title_depth: int = 0
        self._ffa_title_buf: list[str] = []
        self._ffa_headers: list[str] = []
        self._ffa_rows: list[dict[str, Any]] = []
        self._in_tr: bool = False
        self._tr_is_head: bool = False
        self._tr_status: str = ""
        self._tr_cells: list[dict[str, Any]] = []
        self._in_cell: bool = False
        self._cell_buf: list[str] = []
        self._cell_full_name: str = ""
        self._cell_short_tag: str = ""
        self._cell_icon: str = ""
        self._cell_icon_dark: str = ""
        self._cell_icon_light: str = ""
        self._cell_flag: str = ""
        self._cell_has_wwcd_img: bool = False
        self._in_name_full: bool = False
        self._name_full_buf: list[str] = []
        self._in_name_short: bool = False
        self._name_short_buf: list[str] = []

        # panel-table fallback state
        self._in_pt: bool = False
        self._pt_depth: int = 0
        self._pt_rows: list[list[str]] = []
        self._in_pt_row: bool = False
        self._pt_row_depth: int = 0
        self._pt_row_cells: list[str] = []
        self._in_pt_cell: bool = False
        self._pt_cell_depth: int = 0
        self._pt_cell_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        cls = attr.get("class") or ""
        cls_tokens = set(cls.split())

        if tag in {"h2", "h3", "h4"}:
            self._in_heading = True
            self._heading_buf = []

        if tag == "div":
            self._div_depth += 1

            # Infobox detection
            if "fo-nttax-infobox" in cls_tokens and not self._in_infobox:
                self._in_infobox = True
                self._infobox_depth = self._div_depth

            if self._in_infobox:
                if "infobox-header" in cls_tokens and "infobox-header-2" not in cls_tokens and not self.title:
                    self._in_ib_header = True
                    self._ib_header_depth = self._div_depth
                    self._ib_header_buf = []
                elif "infobox-description" in cls_tokens:
                    self._in_ib_desc = True
                    self._ib_desc_buf = []
                elif self._pending_ib_key and not self._in_ib_val and not self._in_ib_desc:
                    self._in_ib_val = True
                    self._ib_val_depth = self._div_depth
                    self._ib_val_buf = []

            # Outer team-participant-card detection
            if "team-participant-card" in cls_tokens and not self._in_card_root:
                self._in_card_root = True
                self._card_root_depth = self._div_depth
                self._pcard_name = ""
                self._pcard_wiki = ""
                self._pcard_icon = ""
                self._pcard_icon_dark = ""
                self._pcard_icon_light = ""
                self._pcard_qualifier = ""
                self._pcard_roster = []

            # Participant compact card detection
            if "team-participant-card__opponent-compact" in cls_tokens and not self._in_pcard:
                self._in_pcard = True
                self._pcard_depth = self._div_depth

            # Roster sections inside team-participant-card
            if self._in_card_root:
                area = attr.get("data-toggle-area-content") or ""
                if area in {"1", "2", "3"}:
                    self._roster_area = area
                    self._roster_area_depth = self._div_depth
                elif "team-participant-card__member" in cls_tokens and not self._in_member:
                    self._in_member = True
                    self._member_depth = self._div_depth
                    self._member_name = ""
                    self._member_flag = ""
                    self._member_country = ""
                    self._member_role = ""
                elif self._in_member and "team-participant-card__member-role-right" in cls_tokens and not self._in_member_role:
                    self._in_member_role = True
                    self._member_role_depth = self._div_depth
                    self._member_role_buf = []

            # standings-ffa detection
            if "standings-ffa" in cls_tokens and not self._in_ffa:
                self._in_ffa = True
                self._ffa_depth = self._div_depth
                self._ffa_title = ""
                self._ffa_headers = []
                self._ffa_rows = []
            elif self._in_ffa and "table2__title" in cls_tokens and not self._in_ffa_title:
                self._in_ffa_title = True
                self._ffa_title_depth = self._div_depth
                self._ffa_title_buf = []

            # panel-table fallback detection
            if "panel-table" in cls_tokens and not self._in_pt and not self._in_ffa:
                self._in_pt = True
                self._pt_depth = self._div_depth
                self._pt_rows = []
            elif self._in_pt:
                if "panel-table__row" in cls_tokens and not self._in_pt_row:
                    self._in_pt_row = True
                    self._pt_row_depth = self._div_depth
                    self._pt_row_cells = []
                elif "panel-table__cell" in cls_tokens and self._in_pt_row and not self._in_pt_cell:
                    self._in_pt_cell = True
                    self._pt_cell_depth = self._div_depth
                    self._pt_cell_buf = []

        if tag == "span":
            if self._in_ib_header and "infobox-buttons" in cls_tokens:
                self._skip_ib_buttons += 1
            elif self._skip_ib_buttons > 0:
                self._skip_ib_buttons += 1

            if self._in_card_root and "team-participant-card__qualifier-details" in cls_tokens and not self._pcard_qualifier and not self._in_qual_details:
                self._in_qual_details = True
                self._qual_details_depth = 1
                self._qual_details_buf = []
            elif self._in_qual_details:
                self._qual_details_depth += 1

            if self._in_pcard or self._in_cell or self._in_member:
                if "team-template-image-icon" in cls_tokens:
                    if "team-template-darkmode" in cls_tokens:
                        self._icon_mode = "dark"
                    elif "team-template-lightmode" in cls_tokens:
                        self._icon_mode = "light"
                    else:
                        self._icon_mode = "all"
                    self._icon_span_depth = 1
                elif "flag" in cls_tokens and not self._icon_mode:
                    self._icon_mode = "flag"
                    self._icon_span_depth = 1
                elif self._icon_span_depth > 0:
                    self._icon_span_depth += 1

            if self._in_pcard and "name" in cls_tokens and not self._in_pcard_name:
                self._in_pcard_name = True
                self._pcard_name_buf = []

            if self._in_member and "name" in cls_tokens and not self._in_member_name:
                self._in_member_name = True
                self._member_name_buf = []

            if self._in_cell:
                if "name" in cls_tokens and "hidden-xs" in cls_tokens:
                    self._in_name_full = True
                    self._name_full_buf = []
                elif "name" in cls_tokens and "visible-xs" in cls_tokens:
                    self._in_name_short = True
                    self._name_short_buf = []

        if tag == "a" and self._in_pcard and self._in_pcard_name and not self._pcard_wiki:
            href = attr.get("href") or ""
            if href.startswith("/pubgmobile/") and "index.php" not in href:
                try:
                    self._pcard_wiki = validate_slug(href[len("/pubgmobile/") :])
                except ValueError:
                    pass

        if tag == "img" and (self._in_pcard or self._in_cell or self._in_member):
            url = validate_icon_url(attr.get("src"))
            if url and self._icon_mode:
                if self._in_member and self._icon_mode == "flag" and not self._member_flag:
                    self._member_flag = url
                    self._member_country = clean_text(attr.get("title") or attr.get("alt") or "", 32)
                elif self._in_pcard:
                    if self._icon_mode == "dark" and not self._pcard_icon_dark:
                        self._pcard_icon_dark = url
                    elif self._icon_mode == "light" and not self._pcard_icon_light:
                        self._pcard_icon_light = url
                    elif self._icon_mode == "all" and not self._pcard_icon:
                        self._pcard_icon = url
                    elif self._icon_mode == "flag" and not self._pcard_icon:
                        self._pcard_icon = url
                elif self._in_cell and not self._tr_is_head:
                    if self._icon_mode == "dark" and not self._cell_icon_dark:
                        self._cell_icon_dark = url
                    elif self._icon_mode == "light" and not self._cell_icon_light:
                        self._cell_icon_light = url
                    elif self._icon_mode == "all" and not self._cell_icon:
                        self._cell_icon = url
                    elif self._icon_mode == "flag" and not self._cell_flag:
                        self._cell_flag = url

        if self._in_ffa:
            if tag == "tr" and ("table2__row--head" in cls_tokens or "table2__row--body" in cls_tokens):
                self._in_tr = True
                self._tr_is_head = "table2__row--head" in cls_tokens
                self._tr_status = clean_text(attr.get("data-position-status") or "", 12).lower()
                self._tr_cells = []
            elif self._in_tr and tag in {"th", "td"}:
                self._in_cell = True
                self._cell_buf = []
                self._cell_full_name = ""
                self._cell_short_tag = ""
                self._cell_icon = ""
                self._cell_icon_dark = ""
                self._cell_icon_light = ""
                self._cell_flag = ""
                self._cell_has_wwcd_img = False
            elif self._in_cell and tag == "img":
                alt = (attr.get("alt") or "") + " " + (attr.get("title") or "")
                if "wwcd" in alt.lower() or "chicken" in alt.lower():
                    self._cell_has_wwcd_img = True

    def handle_data(self, data: str) -> None:
        if self._in_heading:
            self._heading_buf.append(data)
        if self._in_ib_header and self._skip_ib_buttons == 0:
            self._ib_header_buf.append(data)
        if self._in_ib_desc:
            self._ib_desc_buf.append(data)
        if self._in_ib_val:
            self._ib_val_buf.append(data)
        if self._in_pcard_name:
            self._pcard_name_buf.append(data)
        if self._in_qual_details:
            self._qual_details_buf.append(data)
        if self._in_member_name:
            self._member_name_buf.append(data)
        if self._in_member_role:
            self._member_role_buf.append(data)
        if self._in_ffa_title:
            self._ffa_title_buf.append(data)
        if self._in_cell:
            self._cell_buf.append(data)
            if self._in_name_full:
                self._name_full_buf.append(data)
            if self._in_name_short:
                self._name_short_buf.append(data)
        if self._in_pt_cell:
            self._pt_cell_buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"h2", "h3", "h4"} and self._in_heading:
            self._in_heading = False
            h = clean_text("".join(self._heading_buf), 64)
            h = re.sub(r"\[edit\]$", "", h).strip()
            if h:
                self._last_heading = h

        if tag == "span":
            if self._skip_ib_buttons > 0:
                self._skip_ib_buttons -= 1
            if self._in_qual_details:
                self._qual_details_depth -= 1
                if self._qual_details_depth == 0:
                    self._in_qual_details = False
                    self._pcard_qualifier = clean_text("".join(self._qual_details_buf), 48)
            if self._icon_span_depth > 0:
                self._icon_span_depth -= 1
                if self._icon_span_depth == 0:
                    self._icon_mode = ""
            if self._in_pcard_name:
                self._in_pcard_name = False
                self._pcard_name = clean_text("".join(self._pcard_name_buf), 48)
            if self._in_member_name:
                self._in_member_name = False
                self._member_name = clean_text("".join(self._member_name_buf), 32)
            if self._in_name_full:
                self._in_name_full = False
                self._cell_full_name = clean_text("".join(self._name_full_buf), 48)
            if self._in_name_short:
                self._in_name_short = False
                self._cell_short_tag = clean_text("".join(self._name_short_buf), 16)

        if self._in_cell and tag in {"th", "td"}:
            self._in_cell = False
            raw_text = clean_text("".join(self._cell_buf), 64)
            if self._tr_is_head and not raw_text and self._cell_has_wwcd_img:
                raw_text = "WWCD"
            self._tr_cells.append(
                {
                    "text": raw_text,
                    "full": self._cell_full_name,
                    "tag": self._cell_short_tag,
                    "icon": self._cell_icon or self._cell_flag,
                    "iconDark": self._cell_icon_dark,
                    "iconLight": self._cell_icon_light,
                }
            )

        if self._in_tr and tag == "tr":
            self._in_tr = False
            if self._tr_is_head and self._tr_cells and not self._ffa_headers:
                self._ffa_headers = [c["text"] for c in self._tr_cells]
            elif not self._tr_is_head and self._tr_cells and len(self._ffa_rows) < MAX_ROWS:
                row = self._build_ffa_row(self._ffa_headers, self._tr_cells, self._tr_status)
                if row:
                    self._ffa_rows.append(row)

        if tag == "div":
            if self._in_ib_header and self._div_depth == self._ib_header_depth:
                self._in_ib_header = False
                self.title = clean_text("".join(self._ib_header_buf), 80)
            if self._in_ib_desc:
                self._in_ib_desc = False
                self._pending_ib_key = clean_text("".join(self._ib_desc_buf), 32).rstrip(":").lower()
            if self._in_ib_val and self._div_depth == self._ib_val_depth:
                self._in_ib_val = False
                val = clean_text("".join(self._ib_val_buf), 80)
                if self._pending_ib_key and val:
                    self.infobox[self._pending_ib_key] = val
                self._pending_ib_key = ""
            if self._in_infobox and self._div_depth == self._infobox_depth:
                self._in_infobox = False

            if self._in_pcard and self._div_depth == self._pcard_depth:
                self._in_pcard = False

            if self._in_member_role and self._div_depth == self._member_role_depth:
                self._in_member_role = False
                self._member_role = clean_text("".join(self._member_role_buf), 24)

            if self._in_member and self._div_depth == self._member_depth:
                self._in_member = False
                if self._member_name and len(self._pcard_roster) < MAX_ROSTER_MEMBERS:
                    group = "sub" if self._roster_area == "2" else ("staff" if self._roster_area == "3" else "main")
                    role = self._member_role or ("Sub" if group == "sub" else ("Staff" if group == "staff" else "Player"))
                    self._pcard_roster.append(
                        {
                            "name": self._member_name,
                            "flag": self._member_flag,
                            "country": self._member_country,
                            "group": group,
                            "role": role,
                        }
                    )

            if self._roster_area and self._div_depth == self._roster_area_depth:
                self._roster_area = ""
                self._roster_area_depth = 0

            if self._in_card_root and self._div_depth == self._card_root_depth:
                self._in_card_root = False
                name = self._pcard_name
                if name and name.upper() != "TBD" and name not in self._seen_participants and len(self.participants) < MAX_PARTICIPANTS:
                    self._seen_participants.add(name)
                    self.participants.append(
                        {
                            "team": name,
                            "wikiPage": self._pcard_wiki,
                            "qualifier": self._pcard_qualifier,
                            "icon": self._pcard_icon or self._pcard_icon_dark or self._pcard_icon_light,
                            "iconDark": self._pcard_icon_dark or self._pcard_icon,
                            "iconLight": self._pcard_icon_light or self._pcard_icon,
                            "roster": self._pcard_roster,
                        }
                    )

            if self._in_ffa_title and self._div_depth == self._ffa_title_depth:
                self._in_ffa_title = False
                self._ffa_title = clean_text("".join(self._ffa_title_buf), 64)

            if self._in_ffa and self._div_depth == self._ffa_depth:
                self._in_ffa = False
                if len(self.stages) < MAX_STAGES and self._ffa_rows:
                    stage_name = self._ffa_title or self._last_heading or f"Stage {len(self.stages) + 1}"
                    self.stages.append(
                        {
                            "name": stage_name,
                            "rows": self._ffa_rows,
                        }
                    )

            if self._in_pt_cell and self._div_depth == self._pt_cell_depth:
                self._in_pt_cell = False
                self._pt_row_cells.append(clean_text("".join(self._pt_cell_buf), 48))

            if self._in_pt_row and self._div_depth == self._pt_row_depth:
                self._in_pt_row = False
                if self._pt_row_cells:
                    self._pt_rows.append(self._pt_row_cells)

            if self._in_pt and self._div_depth == self._pt_depth:
                self._in_pt = False
                stage = self._build_panel_table_stage(self._pt_rows, self._last_heading)
                if stage and len(self.panel_stages) < MAX_STAGES:
                    self.panel_stages.append(stage)

            self._div_depth = max(0, self._div_depth - 1)

    @staticmethod
    def _build_ffa_row(
        headers: list[str], cells: list[dict[str, Any]], status: str
    ) -> dict[str, Any] | None:
        if len(cells) < 3:
            return None
        col_map: dict[str, int] = {}
        for i, h in enumerate(headers):
            hl = h.lower()
            if hl == "#" or "rank" in hl:
                col_map["rank"] = i
            elif "participant" in hl or "team" in hl:
                col_map["team"] = i
            elif "total" in hl or hl == "pts":
                col_map["total"] = i
            elif "match" in hl or hl == "mp":
                col_map["matches"] = i
            elif "wwcd" in hl or "chicken" in hl:
                col_map["wwcd"] = i
            elif "place" in hl:
                col_map["place"] = i
            elif "elim" in hl or "kill" in hl:
                col_map["elim"] = i

        ri = col_map.get("rank", 0)
        ti = col_map.get("team", 1)
        pi = col_map.get("total", 2)

        rank_val = parse_int_or_dash(cells[ri]["text"]) if ri < len(cells) else None
        team_cell = cells[ti] if ti < len(cells) else {"text": "", "full": "", "tag": "", "icon": "", "iconDark": "", "iconLight": ""}
        team_name = team_cell["full"] or team_cell["text"]
        team_tag = team_cell["tag"]
        if not team_name or team_name.upper() == "TBD":
            team_name = "TBD"

        def val_at(key: str) -> int | None:
            idx = col_map.get(key)
            if idx is None or idx >= len(cells):
                return None
            return parse_int_or_dash(cells[idx]["text"])

        total_pts = parse_int_or_dash(cells[pi]["text"]) if pi < len(cells) else None
        icon = team_cell.get("icon") or ""
        icon_dark = team_cell.get("iconDark") or icon
        icon_light = team_cell.get("iconLight") or icon
        return {
            "rank": rank_val,
            "team": clean_text(team_name, 48),
            "tag": clean_text(team_tag, 16),
            "icon": icon or icon_dark or icon_light,
            "iconDark": icon_dark,
            "iconLight": icon_light,
            "total": total_pts,
            "matches": val_at("matches"),
            "wwcd": val_at("wwcd"),
            "place": val_at("place"),
            "elim": val_at("elim"),
            "status": status if status in {"up", "stay", "down"} else "",
        }

    @staticmethod
    def _build_panel_table_stage(rows: list[list[str]], heading: str) -> dict[str, Any] | None:
        if len(rows) < 2:
            return None
        hdr = [c.lower() for c in rows[0]]
        if not any("rank" in h for h in hdr) or not any("participant" in h for h in hdr):
            return None
        if any(h.startswith("game ") for h in hdr):
            return None
        ri = next((i for i, h in enumerate(hdr) if "rank" in h), 0)
        ti = next((i for i, h in enumerate(hdr) if "participant" in h), 1)
        pi = next((i for i, h in enumerate(hdr) if "total" in h or h == "pts"), 2)
        pli = next((i for i, h in enumerate(hdr) if "place" in h), None)
        eli = next((i for i, h in enumerate(hdr) if "kill" in h or "elim" in h), None)

        out_rows: list[dict[str, Any]] = []
        for r in rows[1 : MAX_ROWS + 1]:
            if len(r) <= max(ri, ti, pi):
                continue
            out_rows.append(
                {
                    "rank": parse_int_or_dash(r[ri]),
                    "team": clean_text(r[ti], 48) or "TBD",
                    "tag": "",
                    "icon": "",
                    "iconDark": "",
                    "iconLight": "",
                    "total": parse_int_or_dash(r[pi]),
                    "matches": None,
                    "wwcd": None,
                    "place": parse_int_or_dash(r[pli]) if pli is not None and pli < len(r) else None,
                    "elim": parse_int_or_dash(r[eli]) if eli is not None and eli < len(r) else None,
                    "status": "",
                }
            )
        if not out_rows:
            return None
        return {"name": heading or "Overall Standings", "rows": out_rows}


def parse_tournament_standings(html: str, page: str) -> dict[str, Any]:
    parser = TournamentPageParser()
    parser.feed(html)
    stages = parser.stages if parser.stages else parser.panel_stages

    # Enrich standings rows missing icons from participant cards when team names match.
    p_by_name = {p["team"].lower(): p for p in parser.participants}
    for stage in stages:
        for row in stage.get("rows") or []:
            if not row.get("icon"):
                match = p_by_name.get(str(row.get("team", "")).lower())
                if match:
                    row["icon"] = match.get("icon", "")
                    row["iconDark"] = match.get("iconDark", "")
                    row["iconLight"] = match.get("iconLight", "")

    default_idx = max(0, len(stages) - 1)
    for idx in range(len(stages) - 1, -1, -1):
        rows = stages[idx].get("rows") or []
        has_points = any(
            r.get("team") != "TBD" and isinstance(r.get("total"), int) and r["total"] > 0
            for r in rows
        )
        if has_points:
            default_idx = idx
            break

    ib = parser.infobox
    return {
        "rosterVersion": ROSTER_SCHEMA_VERSION,
        "page": page,
        "title": parser.title or clean_text(page.replace("_", " "), 80),
        "location": ib.get("location", ""),
        "prize": ib.get("prize pool", ""),
        "startDate": ib.get("start date", ""),
        "endDate": ib.get("end date", ""),
        "tier": ib.get("liquipedia tier", ""),
        "participants": parser.participants,
        "stages": stages,
        "defaultStageIndex": default_idx,
    }


def cmd_list(force: bool) -> dict[str, Any]:
    cdir = cache_dir()
    cpath = cdir / "tournaments.json"
    now = time.time()
    cached = read_cache(cpath)

    if cached and not force and (now - float(cached.get("fetchedAt", 0))) < LIST_CACHE_TTL_SEC:
        cached["cached"] = True
        return cached

    if cached and (now - last_network_ts(cdir)) < MIN_LIVE_INTERVAL_SEC:
        cached["cached"] = True
        cached["cooldown"] = True
        return cached

    try:
        record_network_ts(cdir, now)
        html = fetch_parsed_html("Main_Page")
        tournaments = parse_main_page_tournaments(html)
        payload: dict[str, Any] = {
            "ok": True,
            "fetchedAt": int(now),
            "cached": False,
            "tournaments": tournaments,
        }
        write_cache(cpath, payload)
        return payload
    except Exception as exc:
        err_msg = clean_text(str(exc), 120)
        if cached:
            cached["cached"] = True
            cached["stale"] = True
            cached["error"] = err_msg
            return cached
        return {
            "ok": False,
            "fetchedAt": int(now),
            "cached": False,
            "tournaments": [],
            "error": err_msg,
        }


def cmd_standings(page: str, force: bool) -> dict[str, Any]:
    slug = validate_slug(page)
    cdir = cache_dir()
    digest = hashlib.sha256(slug.encode("utf-8")).hexdigest()[:16]
    cpath = cdir / f"standings_{digest}.json"
    now = time.time()
    cached = read_cache(cpath)

    if cached and not force and (now - float(cached.get("fetchedAt", 0))) < STANDINGS_CACHE_TTL_SEC and cached.get("rosterVersion") == ROSTER_SCHEMA_VERSION:
        cached["cached"] = True
        return cached

    if cached and (now - last_network_ts(cdir)) < MIN_LIVE_INTERVAL_SEC and cached.get("rosterVersion") == ROSTER_SCHEMA_VERSION:
        cached["cached"] = True
        cached["cooldown"] = True
        return cached

    try:
        record_network_ts(cdir, now)
        html = fetch_parsed_html(slug)
        parsed = parse_tournament_standings(html, slug)
        payload: dict[str, Any] = {
            "ok": True,
            "fetchedAt": int(now),
            "cached": False,
            **parsed,
        }
        write_cache(cpath, payload)
        return payload
    except Exception as exc:
        err_msg = clean_text(str(exc), 120)
        if cached:
            cached["cached"] = True
            cached["stale"] = True
            cached["error"] = err_msg
            return cached
        return {
            "ok": False,
            "fetchedAt": int(now),
            "cached": False,
            "page": slug,
            "participants": [],
            "stages": [],
            "defaultStageIndex": 0,
            "error": err_msg,
        }


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(json.dumps({"ok": False, "error": "Usage: pubgm_fetch.py [list|standings <page>] [--force]"}))
        return 1

    action = argv[1]
    force = "--force" in argv[2:]
    try:
        if action == "list":
            result = cmd_list(force=force)
        elif action == "standings":
            args = [a for a in argv[2:] if a != "--force"]
            if not args:
                raise ValueError("Missing tournament page slug")
            result = cmd_standings(args[0], force=force)
        else:
            raise ValueError(f"Unknown action: {action}")
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": clean_text(str(exc), 120)}))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))

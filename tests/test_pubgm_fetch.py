#!/usr/bin/env python3
"""Unit and safety regression tests for pubgm_fetch.py."""

import gzip
import io
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import pubgm_fetch as fetch


class TestSafetyAndValidation(unittest.TestCase):
    def test_clean_text_neutralizes_markup_and_controls(self) -> None:
        raw = '<img src="https://example.invalid/tracker">Team Alpha\x00\x07 <script>alert(1)</script>'
        cleaned = fetch.clean_text(raw, 80)
        self.assertNotIn("<", cleaned)
        self.assertNotIn(">", cleaned)
        self.assertNotIn("\x00", cleaned)
        self.assertEqual(cleaned, "Team Alpha alert(1)")

    def test_clean_text_truncates_long_strings(self) -> None:
        cleaned = fetch.clean_text("A" * 200, 48)
        self.assertEqual(len(cleaned), 48)
        self.assertTrue(cleaned.endswith("…"))

    def test_validate_slug(self) -> None:
        self.assertEqual(
            fetch.validate_slug("PUBG_Mobile_Global_Championship/2026"),
            "PUBG_Mobile_Global_Championship/2026",
        )
        for bad in ["", "/etc/passwd", "../secret", "Page?x=1", "Page#sec", "a" * 200, "bad slug"]:
            with self.assertRaises(ValueError):
                fetch.validate_slug(bad)


class TestParsers(unittest.TestCase):
    def test_main_page_ticker_parsing_and_bounds(self) -> None:
        items_html = []
        for i in range(35):
            items_html.append(
                f'<li><div data-filter-category="pubgm" data-filter-group="tournamentsticker-game">'
                f'<div class="generic-label label--tier">S</div>'
                f'<span class="tournaments-list-item__name">'
                f'<a href="/pubgmobile/Event_{i}"><img src="https://example.invalid/x">Event {i}</a>'
                f'</span>'
                f'<span class="tournaments-list-item__prizepool">$100,000</span>'
                f'<span class="tournaments-list-item__date">Dec 14–20</span>'
                f'</div></li>'
            )
        html = (
            '<div class="general-collapsible" data-collapsible-storage-key="tournaments-ticker-ongoing">'
            f'<ul>{"".join(items_html)}</ul>'
            '<div class="tournaments-ticker__empty"></div></div>'
        )
        parsed = fetch.parse_main_page_tournaments(html)
        self.assertEqual(len(parsed), fetch.MAX_TOURNAMENTS)
        self.assertEqual(parsed[0]["phase"], "ongoing")
        self.assertEqual(parsed[0]["tier"], "S")
        self.assertEqual(parsed[0]["name"], "Event 0")
        self.assertNotIn("<", parsed[0]["name"])

    def test_standings_ffa_and_infobox_parsing(self) -> None:
        html = """
        <div class="fo-nttax-infobox">
          <div><div class="infobox-header">PMGC 2026 &lt;img src=x&gt;</div></div>
          <div><div class="infobox-cell-2 infobox-description">Location:</div><div>Istanbul</div></div>
          <div><div class="infobox-cell-2 infobox-description">Prize Pool:</div><div>$3,000,000 USD</div></div>
          <div><div class="infobox-cell-2 infobox-description">Start Date:</div><div>2026-11-26</div></div>
          <div><div class="infobox-cell-2 infobox-description">End Date:</div><div>2026-12-13</div></div>
        </div>
        <div class="table2 table2--generic standings-ffa">
          <div class="table2__title">Group Stage</div>
          <table>
            <tr class="table2__row--head"><th>#</th><th>Participants</th><th>Total Points</th></tr>
            <tr class="table2__row--body" data-position-status="up">
              <td>1</td><td><span class="name hidden-xs">Alpha7</span><span class="name visible-xs">A7</span></td><td><b>0</b></td>
            </tr>
          </table>
        </div>
        <div class="table2 table2--generic standings-ffa">
          <div class="table2__title">Grand Finals</div>
          <table>
            <tr class="table2__row--head">
              <th>#</th><th>Participants</th><th>Total Points</th><th>Matches Played</th>
              <th><img alt="WWCD"></th><th>Place Points</th><th>Elim. Points</th>
            </tr>
            <tr class="table2__row--body" data-position-status="up">
              <td>1</td><td><span class="name hidden-xs">Dplus</span><span class="name visible-xs">DK</span></td>
              <td><b>172</b></td><td>19</td><td>4</td><td>70</td><td>102</td>
            </tr>
            <tr class="table2__row--body" data-position-status="down">
              <td>2</td><td><span class="name hidden-xs">&lt;img src="https://example.invalid/t"&gt;Team X</span><span class="name visible-xs">TX</span></td>
              <td><b>150</b></td><td>19</td><td>2</td><td>50</td><td>100</td>
            </tr>
          </table>
        </div>
        """
        st = fetch.parse_tournament_standings(html, "PUBG_Mobile_Global_Championship/2026")
        self.assertEqual(st["location"], "Istanbul")
        self.assertEqual(st["prize"], "$3,000,000 USD")
        self.assertEqual(len(st["stages"]), 2)
        self.assertEqual(st["defaultStageIndex"], 1)
        finals = st["stages"][1]
        self.assertEqual(finals["name"], "Grand Finals")
        self.assertEqual(finals["rows"][0]["team"], "Dplus")
        self.assertEqual(finals["rows"][0]["tag"], "DK")
        self.assertEqual(finals["rows"][0]["wwcd"], 4)
        self.assertEqual(finals["rows"][0]["total"], 172)
        self.assertEqual(finals["rows"][0]["status"], "up")
        self.assertNotIn("<", finals["rows"][1]["team"])
        self.assertEqual(finals["rows"][1]["team"], "Team X")

    def test_panel_table_fallback(self) -> None:
        html = """
        <h3>Overall Standings</h3>
        <div class="panel-table">
          <div class="panel-table__row row--header">
            <div class="panel-table__cell">Rank</div>
            <div class="panel-table__cell">Participant</div>
            <div class="panel-table__cell">Total Points</div>
            <div class="panel-table__cell">Placement Points</div>
            <div class="panel-table__cell">Kill Points</div>
          </div>
          <div class="panel-table__row">
            <div class="panel-table__cell">1st</div>
            <div class="panel-table__cell">eArena</div>
            <div class="panel-table__cell">20</div>
            <div class="panel-table__cell">10</div>
            <div class="panel-table__cell">10</div>
          </div>
        </div>
        """
        st = fetch.parse_tournament_standings(html, "Fallback_Event/2026")
        self.assertEqual(len(st["stages"]), 1)
        self.assertEqual(st["stages"][0]["rows"][0]["team"], "eArena")
        self.assertEqual(st["stages"][0]["rows"][0]["total"], 20)
        self.assertEqual(st["stages"][0]["rows"][0]["place"], 10)
        self.assertEqual(st["stages"][0]["rows"][0]["elim"], 10)

    def test_participants_and_icon_validation(self) -> None:
        self.assertEqual(
            fetch.validate_icon_url("/commons/images/thumb/5/57/Team_Soul_2019_allmode.png/41px-Team_Soul_2019_allmode.png"),
            "https://liquipedia.net/commons/images/thumb/5/57/Team_Soul_2019_allmode.png/41px-Team_Soul_2019_allmode.png",
        )
        for bad_url in [
            "https://evil.example/a.png",
            "/commons/images/../secret.png",
            "/commons/images/a.svg",
            "/commons/images/a.png?x=1",
        ]:
            self.assertEqual(fetch.validate_icon_url(bad_url), "")

        html = """
        <div class="general-collapsible collapsed team-participant-card">
          <div class="team-participant-card__header">
            <div class="team-participant-card__header-main">
              <div class="team-participant-card__opponent-compact">
                <div class="block-team">
                  <span class="team-template-image-icon team-template-lightmode">
                    <img src="/commons/images/thumb/1/11/Logo_lightmode.png/40px-Logo_lightmode.png" />
                  </span>
                  <span class="team-template-image-icon team-template-darkmode">
                    <img src="/commons/images/thumb/2/22/Logo_darkmode.png/40px-Logo_darkmode.png" />
                  </span>
                  <span class="name"><a href="/pubgmobile/Team_A">Team A</a></span>
                </div>
              </div>
            </div>
          </div>
          <div class="team-participant-card__qualifier">
            <span class="team-participant-card__qualifier-details">Host Country</span>
          </div>
          <div class="should-collapse team-participant-card__content">
            <div data-toggle-area-content="1">
              <div class="team-participant-card__member">
                <div class="team-participant-card__member-name">
                  <div class="block-player">
                    <span class="flag"><img title="India" src="/commons/images/thumb/b/bb/In_hd.png/36px-In_hd.png" /></span>
                    <span class="name"><a href="/pubgmobile/Alpha">&lt;img src=x&gt;Alpha</a></span>
                  </div>
                </div>
              </div>
            </div>
            <div data-toggle-area-content="3">
              <div class="team-participant-card__member">
                <div class="team-participant-card__member-name">
                  <div class="block-player">
                    <span class="flag"><img title="India" src="/commons/images/thumb/b/bb/In_hd.png/36px-In_hd.png" /></span>
                    <span class="name"><a href="/pubgmobile/CoachX">CoachX</a></span>
                  </div>
                </div>
                <div class="team-participant-card__member-role-right">Coach</div>
              </div>
            </div>
          </div>
        </div>
        <div class="general-collapsible collapsed team-participant-card">
          <div class="team-participant-card__opponent-compact">
            <div class="block-team">
              <span class="team-template-image-icon">
                <img src="/commons/images/thumb/5/53/Flag_of_Indonesia_4_by_3.png/67px-Flag_of_Indonesia_4_by_3.png" />
              </span>
              <span class="name"><a href="/pubgmobile/Team_Indonesia">Indonesia</a></span>
            </div>
          </div>
        </div>
        """
        st = fetch.parse_tournament_standings(html, "Test_Event/2026")
        self.assertEqual(len(st["participants"]), 2)
        self.assertEqual(st["participants"][0]["team"], "Team A")
        self.assertEqual(st["participants"][0]["wikiPage"], "Team_A")
        self.assertEqual(st["participants"][0]["qualifier"], "Host Country")
        self.assertTrue(st["participants"][0]["iconDark"].endswith("Logo_darkmode.png"))
        self.assertTrue(st["participants"][0]["iconLight"].endswith("Logo_lightmode.png"))
        self.assertEqual(len(st["participants"][0]["roster"]), 2)
        self.assertEqual(st["participants"][0]["roster"][0]["name"], "Alpha")
        self.assertEqual(st["participants"][0]["roster"][0]["group"], "main")
        self.assertEqual(st["participants"][0]["roster"][1]["role"], "Coach")
        self.assertEqual(st["participants"][1]["team"], "Indonesia")
        self.assertTrue(st["participants"][1]["icon"].endswith("Flag_of_Indonesia_4_by_3.png"))


class _FakeResp:
    def __init__(self, payload: bytes, encoding: str = "", slow_delay: float = 0.0) -> None:
        self._buf = io.BytesIO(payload)
        self.headers = {"Content-Encoding": encoding} if encoding else {}
        self._slow_delay = slow_delay

    def read(self, size: int = -1) -> bytes:
        if self._slow_delay > 0:
            time.sleep(self._slow_delay)
        return self._buf.read(size)


class TestBoundedStreamingAndDeadline(unittest.TestCase):
    def test_streaming_gzip_valid(self) -> None:
        raw = b'{"parse":{"text":{"*":"<div>ok</div>"}}}'
        compressed = gzip.compress(raw)
        resp = _FakeResp(compressed, encoding="gzip")
        out = fetch.read_bounded_response(
            resp, deadline=time.monotonic() + 5.0, max_wire_bytes=1024, max_decoded_bytes=1024
        )
        self.assertEqual(out, raw)

    def test_streaming_gzip_bomb_hits_decoded_cap(self) -> None:
        # 128 KB of zeros compresses tiny (~200 bytes) but exceeds 4096 decoded cap
        compressed = gzip.compress(b"A" * (128 * 1024))
        self.assertLess(len(compressed), 1024)
        resp = _FakeResp(compressed, encoding="gzip")
        with self.assertRaises(ValueError):
            fetch.read_bounded_response(
                resp, deadline=time.monotonic() + 5.0, max_wire_bytes=4096, max_decoded_bytes=4096
            )

    def test_wire_size_cap_enforced(self) -> None:
        resp = _FakeResp(b"X" * 2048)
        with self.assertRaises(ValueError):
            fetch.read_bounded_response(
                resp, deadline=time.monotonic() + 5.0, max_wire_bytes=512, max_decoded_bytes=4096
            )

    def test_plain_decoded_size_cap_enforced(self) -> None:
        resp = _FakeResp(b"X" * 2048)
        with self.assertRaises(ValueError):
            fetch.read_bounded_response(
                resp, deadline=time.monotonic() + 5.0, max_wire_bytes=4096, max_decoded_bytes=512
            )

    def test_overall_deadline_stops_trickling_response(self) -> None:
        resp = _FakeResp(b"X" * 100, slow_delay=0.05)
        with self.assertRaises(TimeoutError):
            fetch.read_bounded_response(
                resp, deadline=time.monotonic() + 0.01, max_wire_bytes=4096, max_decoded_bytes=4096
            )

    def test_cmd_list_recovers_cleanly_on_deadline(self) -> None:
        with mock.patch.object(fetch, "read_cache", return_value=None), \
             mock.patch.object(fetch, "fetch_parsed_html", side_effect=TimeoutError("Fetch exceeded overall deadline")):
            res = fetch.cmd_list(force=True)
        self.assertFalse(res["ok"])
        self.assertEqual(res["tournaments"], [])
        self.assertIn("deadline", res["error"].lower())

    def test_wall_clock_watchdog_cancels_hung_urlopen(self) -> None:
        def _hung_urlopen(_req, timeout=None):
            time.sleep(2.0)
            raise AssertionError("Should have been aborted by wall-clock watchdog")

        start = time.monotonic()
        with mock.patch.object(fetch.urllib.request, "urlopen", side_effect=_hung_urlopen):
            with self.assertRaises(TimeoutError):
                fetch.fetch_parsed_html("Main_Page", deadline_sec=0.05)
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 0.5)

    def test_wall_clock_watchdog_cancels_trickling_read1(self) -> None:
        class _TrickleResp:
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read1(self, _n: int = -1) -> bytes:
                time.sleep(0.03)
                return b"x"

        start = time.monotonic()
        with mock.patch.object(fetch.urllib.request, "urlopen", return_value=_TrickleResp()):
            with self.assertRaises(TimeoutError):
                fetch.fetch_parsed_html("Main_Page", deadline_sec=0.08)
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 0.5)


if __name__ == "__main__":
    unittest.main()

"""Tests for `api/campaign_export.render_campaign_html`.

The export is the one artifact an agent may send to a client or print, so the
assertions here are about what must never appear: a raw `<script>`, a
`javascript:` href, a `null` rendered as `0`, a `None` on the page, an external
asset reference. Everything else checks the document is complete enough to use
offline — all 14 dates, every day's hook, the checkpoint tables and the
provenance footer.
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api import campaign_model as m  # noqa: E402
from api.campaign_export import render_campaign_html  # noqa: E402
from tests import fixtures_campaign as fx  # noqa: E402


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

class DepthParser(HTMLParser):
    """Tracks tag depth so a document with unbalanced tags fails the test.

    Void elements are ignored, as are the tags a browser repairs silently
    (`p`, `li`), because a missing `</p>` is not the failure this guards
    against; an unclosed `div`/`section`/`table` is.
    """

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
            "meta", "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.stack: list[str] = []
        self.errors: list[str] = []
        self.tags: set[str] = set()
        self.attrs: list[tuple[str, str, str | None]] = []

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        for name, value in attrs:
            self.attrs.append((tag, name, value))
        if tag in self.VOID:
            return
        self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.tags.add(tag)
        for name, value in attrs:
            self.attrs.append((tag, name, value))

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if not self.stack:
            self.errors.append(f"</{tag}> with nothing open")
            return
        if self.stack[-1] == tag:
            self.stack.pop()
            return
        if tag in self.stack:
            # Recover from a mis-nest but record it: the export should not rely
            # on the browser's error recovery.
            while self.stack and self.stack[-1] != tag:
                self.errors.append(f"<{self.stack.pop()}> never closed before </{tag}>")
            if self.stack:
                self.stack.pop()
            return
        self.errors.append(f"stray </{tag}>")


def parse(document: str) -> DepthParser:
    parser = DepthParser()
    parser.feed(document)
    parser.close()
    return parser


def visible_text(document: str) -> str:
    text = re.sub(r"<[^>]+>", " ", document)
    return re.sub(r"\s+", " ", html.unescape(text))


def render(campaign=None, agent=None) -> str:
    return render_campaign_html(campaign if campaign is not None else fx.example_campaign(),
                                agent if agent is not None else fx.rich_agent())


def with_campaign(mutator) -> dict:
    campaign = fx.example_campaign()
    mutator(campaign)
    return campaign


# --------------------------------------------------------------------------- #
# structure
# --------------------------------------------------------------------------- #

class StructureTest(unittest.TestCase):
    def test_renders_a_complete_document(self):
        document = render()
        self.assertTrue(document.startswith("<!doctype html>"))
        for marker in ("<html", "<head", "<body", '<meta charset="utf-8">', "<title>"):
            self.assertIn(marker, document)
        self.assertIn("</html>", document)

    def test_tags_are_balanced(self):
        parser = parse(render())
        self.assertEqual(parser.errors, [], "\n".join(parser.errors[:5]))
        self.assertEqual(parser.stack, [], f"left open: {parser.stack}")

    def test_the_document_is_genuinely_nested(self):
        """A flat, balanced stub would pass a bare depth check; the real
        document nests region, section, table and cell levels."""
        parser = parse(render())
        for required in ("section", "article", "table", "tbody", "td", "h1", "footer"):
            self.assertIn(required, parser.tags)
        self.assertGreater(len(parser.tags), 15)

    def test_all_fourteen_dates_are_present(self):
        campaign = fx.example_campaign()
        document = render(campaign)
        for day in campaign["days"]:
            with self.subTest(day=day["day"]):
                self.assertIn(f'id="day-{day["day"]:02d}"', document)
                self.assertIn(day["date"], document)

    def test_all_fourteen_long_dates_are_rendered(self):
        campaign = fx.example_campaign()
        document = render(campaign)
        from api.campaign_export import _long_date
        for day in campaign["days"]:
            expected = html.escape(_long_date(day["date"]))
            self.assertIn(expected, document, day["date"])

    def test_every_day_hook_is_present_and_escaped(self):
        campaign = fx.example_campaign()
        document = render(campaign)
        for day in campaign["days"]:
            hook = (day.get("creative") or {}).get("hook")
            if hook:
                with self.subTest(day=day["day"]):
                    self.assertIn(html.escape(hook), document)

    def test_each_format_renders_its_own_content(self):
        campaign = fx.example_campaign()
        document = render(campaign)
        # A reel's timed script, a carousel's slides, a story's frames, a static
        # headline and a work day's steps all reach the page.
        self.assertIn(html.escape(campaign["days"][1]["creative"]["scenes"][0]["spoken"]), document)
        self.assertIn(html.escape(campaign["days"][3]["creative"]["slides"][0]["headline"]), document)
        self.assertIn(html.escape(campaign["days"][2]["creative"]["frames"][0]["text"]), document)
        self.assertIn(html.escape(campaign["days"][6]["creative"]["headline"]), document)
        self.assertIn(html.escape(campaign["days"][0]["creative"]["steps"][0]["text"]), document)

    def test_placement_copy_and_local_times_are_present(self):
        campaign = fx.example_campaign()
        document = render(campaign)
        placement = campaign["days"][1]["placements"][0]
        self.assertIn(html.escape(placement["caption"]), document)
        self.assertIn("12:15 PM", document)

    def test_checkpoints_and_revision_and_proposal_are_labelled(self):
        document = render()
        text = visible_text(document)
        for phrase in ("Checkpoints", "Revision log", "Proposal", "Not applied",
                       "Before publishing", "Provenance and limitations"):
            self.assertIn(phrase, text, phrase)

    def test_header_carries_agent_brokerage_area_and_dates(self):
        document = render()
        text = visible_text(document)
        self.assertIn("Jordan Placeholder (fixture)", text)
        self.assertIn("Example Realty Group (fixture)", text)
        self.assertIn("Exampleville, TX", text)
        self.assertIn("America/Los_Angeles", text)
        # A DST boundary is inside the window, so both abbreviations appear,
        # in order.
        self.assertIn("(PST &rarr; PDT)", document)
        self.assertIn("Revision 2", text)

    def test_stylesheet_is_inline_and_complete(self):
        document = render()
        self.assertIn("<style>", document)
        self.assertIn("@media print", document)
        self.assertIn("prefers-color-scheme:dark", document)
        self.assertIn("break-inside:avoid", document)
        self.assertNotIn('rel="stylesheet"', document)

    def test_document_is_self_contained(self):
        document = render()
        parser = parse(document)
        for tag, name, value in parser.attrs:
            if tag == "link":
                self.fail(f"<link> is an external reference: {name}={value}")
            if tag == "img":
                self.fail(f"<img> needs a file the export cannot carry: {name}={value}")
            if tag == "script":
                self.fail("<script> in a document that must be script-free")
            if name == "src":
                self.fail(f"{tag} has a src: {value}")

    def test_no_script_anywhere(self):
        document = render()
        self.assertNotIn("<script", document.lower())
        self.assertNotIn("javascript:", document.lower())
        self.assertNotIn("onclick", document.lower())
        self.assertNotIn("onload", document.lower())

    def test_no_external_hosts_beyond_rendered_links(self):
        document = render()
        self.assertNotIn("http://localhost", document)
        self.assertNotIn("127.0.0.1", document)
        for href in re.findall(r'href="([^"]+)"', document):
            if href.startswith("#"):
                continue
            self.assertTrue(href.startswith(("https://", "http://")),
                            f"unexpected href {href!r}")

    def test_no_horizontal_scroll_primitives(self):
        document = render()
        # Long values wrap, and the one table that can outgrow the page is
        # wrapped in a scroll container for screens and a stacked layout on
        # paper.
        self.assertIn("overflow-wrap:anywhere", document)
        self.assertIn(".table-wrap{overflow-x:auto}", document)

    def test_the_stylesheet_braces_are_balanced(self):
        from api.campaign_export import _STYLE
        self.assertEqual(_STYLE.count("{"), _STYLE.count("}"))
        # The mobile block turns the audit table into labelled blocks, so a
        # narrow reading pane never needs a sideways scroll.
        self.assertIn("@media(max-width:760px)", _STYLE)
        self.assertIn("content:attr(data-label)", _STYLE)

    def test_every_internal_anchor_resolves(self):
        document = render()
        ids = re.findall(r'\bid="([^"]+)"', document)
        self.assertEqual(len(ids), len(set(ids)), "duplicate id in the document")
        anchors = {href[1:] for href in re.findall(r'href="(#[^"]+)"', document)}
        self.assertTrue(anchors)
        self.assertEqual(sorted(anchors - set(ids)), [])

    def test_day_anchors_match_the_twelve_day_numbering(self):
        document = render()
        for number in range(1, 15):
            self.assertIn(f'id="day-{number:02d}"', document)
        self.assertIn('href="#day-01"', document)

    def test_long_and_non_english_content_still_parses(self):
        name = "María-José Ñúñez-Okonkwo (fixture) " + "Verylongsurname" * 3
        campaign = fx.example_campaign()
        campaign["agentName"] = name
        campaign["settings"]["area"] = "北京市朝阳区 / رام الله / Санкт-Петербург"
        campaign["days"][1]["placements"][0]["caption"] = (
            "Ünïcode “quotes” — em dash; 中文 caption with a verylongunbrokenword" * 4)
        campaign["audit"]["channels"][0]["sources"] = [
            {"title": "x" * 180, "url": "https://example.test/" + "a" * 300}]
        document = render(campaign, {**fx.rich_agent(), "name": name})
        parser = parse(document)
        self.assertEqual(parser.errors, [])
        self.assertEqual(parser.stack, [])
        text = visible_text(document)
        self.assertIn("Verylongsurname", text)
        self.assertIn("北京", text)
        self.assertIn("رام الله", text)
        self.assertNotIn("&amp;quot;", document)


# --------------------------------------------------------------------------- #
# escaping
# --------------------------------------------------------------------------- #

class EscapingTest(unittest.TestCase):
    def test_injected_caption_is_escaped_exactly_once(self):
        payload = '<script>alert(1)</script> & "quotes" \'single\''
        campaign = with_campaign(lambda c: c["days"][1]["placements"][0].update({"caption": payload}))
        document = render(campaign)
        self.assertNotIn("<script", document.lower())
        # Escaped once: the entity text is present, the raw text is not.
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", document)
        self.assertIn("&amp;", document)
        self.assertIn("&quot;quotes&quot;", document)
        # Double-escaping would produce `&amp;lt;`, which a browser prints
        # literally instead of the angle bracket.
        self.assertNotIn("&amp;lt;script&amp;gt;", document)
        self.assertNotIn("&amp;amp;", document)

    def test_injected_text_in_every_field_is_escaped(self):
        poison = '<img src=x onerror="alert(1)"> & <b>bold</b>'
        campaign = fx.example_campaign()
        campaign["agentName"] = poison
        campaign["days"][0]["objective"] = poison
        campaign["days"][2]["creative"]["frames"][0]["text"] = poison
        campaign["days"][3]["creative"]["slides"][0]["headline"] = poison
        campaign["audit"]["channels"][0]["observed"] = poison
        campaign["audit"]["channels"][0]["handle"] = poison
        document = render(campaign)
        self.assertNotIn("<img", document.lower())
        self.assertNotIn("<b>bold</b>", document)
        self.assertEqual(document.lower().count("<script"), 0)
        self.assertIn("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;", document)

    def test_a_quote_in_an_attribute_is_escaped(self):
        campaign = with_campaign(lambda c: c["days"][1].update(
            {"date": '2027-03-13" data-x="1'}))
        document = render(campaign)
        # The date is unparseable and printed as text, never spliced into an
        # attribute unescaped.
        self.assertNotIn('datetime="2027-03-13" data-x=', document)
        self.assertNotIn(' data-x="1"', document)

    def test_a_hostile_day_id_cannot_break_out_of_the_anchor(self):
        campaign = fx.example_campaign()
        campaign["days"][0]["id"] = 'day-01" onmouseover="alert(1)'
        document = render(campaign)
        self.assertNotIn('onmouseover="alert(1)"', document)
        # The anchor is built from the day number, so it is `day-01` regardless.
        self.assertIn('<article class="day" id="day-01">', document)

    def test_every_string_field_in_the_payload_is_escaped(self):
        """Poison every string in both fixtures, then assert no marker survives
        as markup and the document still parses. This is the guard against a
        future field being interpolated without `_esc`."""
        import copy

        marker = "<zzz data-x=\"1\">&"

        def poison(node):
            if isinstance(node, dict):
                return {key: poison(value) for key, value in node.items()}
            if isinstance(node, list):
                return [poison(value) for value in node]
            if isinstance(node, str):
                return f"{marker} {node}"
            return node

        campaign = poison(copy.deepcopy(fx.example_campaign()))
        agent = poison(copy.deepcopy(fx.rich_agent()))
        document = render_campaign_html(campaign, agent)
        self.assertEqual(document.count("<zzz"), 0)
        self.assertNotIn("<script", document.lower())
        self.assertIn("&lt;zzz", document)
        parser = parse(document)
        self.assertEqual(parser.errors, [])
        self.assertEqual(parser.stack, [])

    def test_markup_in_the_agent_name_does_not_break_the_title(self):
        agent = {**fx.rich_agent(), "name": 'A & B <Test> "Agent"'}
        campaign = with_campaign(lambda c: c.update({"agentName": agent["name"]}))
        document = render(campaign, agent)
        self.assertIn("A &amp; B &lt;Test&gt; &quot;Agent&quot;", document)
        title = re.search(r"<title>(.*?)</title>", document, re.S).group(1)
        self.assertNotIn("<Test>", title)

    def test_ampersands_are_not_double_escaped_in_placements(self):
        campaign = with_campaign(lambda c: c["days"][1]["placements"][0].update(
            {"caption": "Parking & the school run — 3pm & later"}))
        document = render(campaign)
        self.assertIn("Parking &amp; the school run", document)


class UrlTest(unittest.TestCase):
    def source_with(self, url: str) -> str:
        campaign = fx.example_campaign()
        campaign["audit"]["channels"][0]["sources"] = [{"title": "Fixture source", "url": url}]
        return render(campaign)

    def audit_hrefs(self, document: str) -> list[str]:
        """Only the audit section's hrefs: the document's own anchors are `#...`."""
        start = document.find('id="audit"')
        end = document.find('id="decision"')
        return [href for href in re.findall(r'href="([^"]+)"', document[start:end])
                if not href.startswith("#")]

    def test_a_javascript_url_in_a_source_is_not_emitted_as_an_href(self):
        document = self.source_with("javascript:alert(document.cookie)")
        self.assertNotIn("javascript:", document.lower())
        # The title still appears; only the link is dropped.
        self.assertIn("Fixture source", document)

    def test_a_data_url_is_not_emitted(self):
        document = self.source_with("data:text/html,<script>alert(1)</script>")
        self.assertNotIn("data:text/html", document)
        self.assertNotIn("<script", document.lower())

    def test_a_protocol_relative_url_is_not_emitted(self):
        # `//host/path` inherits the page's scheme and is not a verified link.
        document = self.source_with("//example.test/page")
        self.assertNotIn('href="//example.test', document)

    def test_credentials_in_a_url_are_not_emitted(self):
        document = self.source_with("https://user:pass@example.test/x")
        self.assertNotIn("user:pass", document)
        self.assertNotIn("SI_SECRET_DBPASSWORD", document)

    def test_a_malformed_url_is_not_emitted(self):
        for bad in ("https://", "not a url", "mailto:someone@example.test", ""):
            with self.subTest(url=bad):
                document = self.source_with(bad)
                hrefs = self.audit_hrefs(document)
                self.assertNotIn(bad, hrefs)
                # Only the channel's own verified page survives in this section.
                self.assertTrue(all(h.startswith(("https://", "http://")) for h in hrefs), hrefs)

    def test_https_and_http_sources_are_linked(self):
        for url in ("https://example.test/page", "http://example.test/page"):
            with self.subTest(url=url):
                document = self.source_with(url)
                self.assertIn(f'href="{url}"', document)
                self.assertIn('rel="noopener noreferrer"', document)

    def test_a_javascript_handle_is_not_printed_at_all(self):
        campaign = fx.example_campaign()
        campaign["audit"]["channels"][0]["handle"] = "javascript:alert(1)"
        document = render(campaign)
        self.assertNotIn("javascript:", document.lower())
        self.assertNotIn("alert(1)", document)

    def test_a_url_shaped_handle_is_dropped_not_linked(self):
        campaign = fx.example_campaign()
        campaign["audit"]["channels"][1]["handle"] = "https://example.test/agent"
        document = render(campaign)
        # The handle field is printed as text; a stray URL in it is noise, so it
        # is omitted rather than linked.
        self.assertNotIn("https://example.test/agent", document)

    def test_a_normal_handle_still_prints(self):
        document = render()
        self.assertIn("@testagent.fixture", document)


# --------------------------------------------------------------------------- #
# null is not zero
# --------------------------------------------------------------------------- #

class NullVersusZeroTest(unittest.TestCase):
    def checkpoint_text(self, campaign) -> str:
        return visible_text(render(campaign))

    def test_a_null_reach_prints_not_checked_and_not_zero(self):
        campaign = fx.example_campaign()
        # Day 7, the Facebook row: reach was never opened.
        row = campaign["checkpoints"][1]["metrics"][1]
        self.assertIsNone(row["reach"])
        text = visible_text(render(campaign))
        start = text.find("Facebook post day-02")
        self.assertNotEqual(start, -1)
        segment = text[start:start + 700]
        reach_cells = re.findall(r"Reach (.+?) Non-follower reach", segment)
        self.assertTrue(reach_cells, segment)
        cell = reach_cells[0]
        self.assertIn("Not checked", cell)
        self.assertNotRegex(cell, r"\b0\b")

    def test_a_measured_zero_prints_zero(self):
        campaign = fx.example_campaign()
        row = campaign["checkpoints"][1]["metrics"][0]
        self.assertEqual(row["reach"], 0)
        document = render(campaign)
        self.assertIn(">0</td>", document)

    def test_a_null_and_a_zero_are_distinguishable_in_the_same_table(self):
        """The day-7 Instagram row has reach 0 and nonFollowerReach null. If the
        renderer ever collapses one into the other, the two cells become equal."""
        campaign = fx.example_campaign()
        row = campaign["checkpoints"][1]["metrics"][0]
        self.assertEqual(row["reach"], 0)
        self.assertIsNone(row["nonFollowerReach"])
        document = render(campaign)
        # Each channel's numbers are one `.change` block; the day-7 Instagram
        # block is the one carrying 120 hours live.
        blocks = document.split('<div class="change">')
        table = next((block for block in blocks
                      if 'data-label="This checkpoint">120<' in block), "")
        self.assertNotEqual(table, "", "the day-7 Instagram metrics block was not found")
        reach_cells = re.findall(r'data-label="This checkpoint">([^<]*)<', table)
        # Hours live, reach, non-follower reach, watch time, saves, shares,
        # profile visits, follows, inquiries - in METRIC_FIELDS order.
        self.assertGreaterEqual(len(reach_cells), len(m.METRIC_FIELDS))
        self.assertEqual(reach_cells[m.METRIC_FIELDS.index("reach")], "0")
        self.assertEqual(reach_cells[m.METRIC_FIELDS.index("nonFollowerReach")], "Not checked")

    def test_a_null_sample_size_prints_not_checked(self):
        document = render()
        self.assertIn("Sample: Not checked", document)

    def test_a_real_sample_size_prints_the_number(self):
        document = render()
        self.assertIn("Sample: 12 posts or listings", document)

    def test_an_unverified_channel_is_labelled_as_such(self):
        text = visible_text(render())
        self.assertIn("Unverified match", text)
        self.assertIn("Confirmed", text)

    def test_a_null_field_in_a_checkpoint_row_is_not_zero(self):
        campaign = fx.example_campaign()
        row = campaign["checkpoints"][1]["metrics"][0]
        # The fixture set saves; null it out and check the cell says so.
        row["saves"] = None
        text = visible_text(render(campaign))
        start = text.find("Instagram post day-02")
        self.assertNotEqual(start, -1)
        segment = text[start:start + 700]
        saves_cells = re.findall(r"Saves (.+?) Shares", segment)
        self.assertTrue(saves_cells, segment)
        self.assertIn("Not checked", saves_cells[0])
        self.assertNotIn(" 0 ", saves_cells[0])


# --------------------------------------------------------------------------- #
# graceful degradation
# --------------------------------------------------------------------------- #

class DegradationTest(unittest.TestCase):
    def test_an_empty_campaign_renders_without_none(self):
        document = render(campaign={})
        text = visible_text(document)
        self.assertNotIn("None", text)
        self.assertNotIn("undefined", text)
        self.assertIn("14-day campaign", text)

    def test_an_empty_deferred_list_prints_no_rows(self):
        campaign = fx.example_campaign()
        campaign["strategy"]["deferred"] = []
        text = visible_text(render(campaign))
        self.assertNotIn("Deliberately deferred", text)
        self.assertNotIn("None", text)

    def test_empty_notes_print_no_rows(self):
        campaign = fx.example_campaign()
        campaign["strategy"]["effort"] = ""
        campaign["strategy"]["why"] = ""
        campaign["audit"]["summary"] = ""
        campaign["audit"]["action"] = ""
        text = visible_text(render(campaign))
        self.assertNotIn("None", text)
        self.assertNotIn("Why this campaign", text)

    def test_a_missing_proposal_and_revision_log_omit_their_sections(self):
        campaign = fx.example_campaign()
        campaign["proposal"] = None
        campaign["revisions"] = []
        document = render(campaign)
        self.assertNotIn('id="proposal"', document)
        self.assertNotIn('id="revisions"', document)
        self.assertNotIn("Pending proposal", visible_text(document))

    def test_a_sparse_agent_renders_without_inventing_presence(self):
        campaign = fx.example_campaign(fx.sparse_agent(), fx.example_settings())
        document = render(campaign, fx.sparse_agent())
        text = visible_text(document)
        self.assertNotIn("None", text)
        # No follower count, no "0 followers": the sparse agent has no social
        # record, so no channel row carries a probability-shaped number.
        self.assertNotIn("812", text)
        self.assertNotIn("0 followers", text.lower())
        # The fixture audit's own unknowns survive, in words.
        self.assertIn("Not visible: Posting frequency, Followers, Reach", text)

    def test_a_work_only_day_says_nothing_is_published(self):
        campaign = fx.example_campaign()
        day = campaign["days"][0]
        self.assertEqual(day["format"], "work")
        document = render(campaign)
        segment = document[document.find('id="day-01"'):document.find('id="day-02"')]
        self.assertIn("Nothing is published from this day", segment)

    def test_a_day_with_no_footage_shows_the_alternative(self):
        document = render()
        self.assertIn("Without footage", document)
        self.assertIn(html.escape(fx.example_campaign()["days"][1]["prepare"]["noFootage"]), document)

    def test_the_diagnosis_keeps_its_prose_bottleneck_and_action(self):
        campaign = fx.example_campaign()
        document = render(campaign)
        text = visible_text(document)
        self.assertIn(campaign["audit"]["summary"], text)
        self.assertIn("Inconsistent publishing", text)  # bottleneck token -> words
        self.assertIn(campaign["audit"]["action"], text)
        self.assertIn("Low", text)  # the audit's own confidence, not a default

    def test_a_confirmed_channel_is_labelled_and_an_unverified_one_is_not(self):
        document = render()
        section = document[document.find('id="audit"'):document.find('id="decision"')]
        self.assertIn('<span class="chip ok">Confirmed</span>', section)
        self.assertIn('<span class="chip warn">Unverified match</span>', section)

    def test_the_diagnosis_prints_no_bottleneck_as_not_established(self):
        campaign = fx.example_campaign()
        campaign["audit"]["bottleneck"] = "unknown"
        campaign["audit"]["summary"] = ""
        text = visible_text(render(campaign))
        self.assertIn("Not established", text)

    def test_a_locked_day_is_visible(self):
        text = visible_text(render())
        self.assertIn("Locked: creative", text)

    def test_an_evidence_day_and_a_hypothesis_day_are_distinguished(self):
        text = visible_text(render())
        self.assertIn("Why, from evidence", text)
        self.assertIn("Why, as a hypothesis", text)

    def test_checkpoint_with_observations_only_says_so(self):
        text = visible_text(render())
        self.assertIn("No numbers were entered", text)


# --------------------------------------------------------------------------- #
# checkpoint arithmetic shown in the export
# --------------------------------------------------------------------------- #

class CheckpointRenderingTest(unittest.TestCase):
    def test_a_zero_baseline_gets_no_percentage(self):
        text = visible_text(render())
        # Day 10 reach against day 7's measured zero: a count, never a rate.
        self.assertIn("no rate", text)
        self.assertNotIn("+inf", text.lower())

    def test_a_positive_baseline_gets_a_percentage(self):
        text = visible_text(render())
        # Saves 12 -> 18 is +6, +50%.
        self.assertIn("+6 (+50%)", text)

    def test_channels_are_never_added(self):
        text = visible_text(render())
        self.assertIn("never added together", text)

    def test_an_unentered_checkpoint_says_it_is_optional(self):
        text = visible_text(render())
        self.assertIn("No results entered for this checkpoint yet", text)
        self.assertIn("day 14", text.lower())


# --------------------------------------------------------------------------- #
# runs both ways
# --------------------------------------------------------------------------- #

class InvocationTest(unittest.TestCase):
    def test_renders_for_every_fixture_format_without_raising(self):
        for index in range(14):
            campaign = fx.example_campaign()
            agent = fx.rich_agent()
            document = render_campaign_html(campaign, agent)
            self.assertIsInstance(document, str)
            self.assertGreater(len(document), 10_000)

    def test_the_export_is_a_pure_function_of_its_arguments(self):
        """Rendering twice must give the same bytes: no clock, no random id and
        no database read may leak into the document."""
        campaign = fx.example_campaign()
        agent = fx.rich_agent()
        first = render_campaign_html(campaign, agent)
        second = render_campaign_html(campaign, agent)
        self.assertEqual(first, second)
        # ...and it never mutates its inputs.
        self.assertEqual(campaign, fx.example_campaign())
        self.assertEqual(agent, fx.rich_agent())


# --------------------------------------------------------------------------- #
# the route the export is served from
# --------------------------------------------------------------------------- #

class ExportRouteTest(unittest.TestCase):
    """The route belongs to the API workstream; this asserts only that the
    function it imports produces a document the browser can open safely.

    `api.config` reads `AMS_DATA_DIR`/`AMS_DB_PATH` at import time, so the app
    is imported here, after the environment points at a throw-away directory,
    and the module cache for the API is dropped first. `setUpClass` then
    asserts the import really landed in the temp directory: a silent import of
    the real database would write fixture agents into it.
    """

    # Only the modules that read the environment at import time need to be
    # re-imported; `campaign_model` and `campaign_export` are pure and are left
    # in the cache so the rest of this file keeps its bindings.
    API_MODULES = ("api.app", "api.store", "api.config", "api.marketing")

    @classmethod
    def _forget_api_modules(cls):
        import api

        for name in cls.API_MODULES:
            sys.modules.pop(name, None)
            # Popping `sys.modules` alone is not enough: the `api` package keeps
            # the old module as an attribute, and `from api import config`
            # returns that stale binding (measured: DATA_DIR stayed on the real
            # data/ directory). Dropping the attribute forces the re-import.
            attribute = name.split(".", 1)[1]
            if hasattr(api, attribute):
                delattr(api, attribute)

    @classmethod
    def setUpClass(cls):
        import tempfile

        cls._tmp = tempfile.TemporaryDirectory()
        cls._data_dir = Path(cls._tmp.name) / "data"
        cls._saved_env = {key: os.environ.get(key) for key in ("AMS_DATA_DIR", "AMS_DB_PATH")}
        os.environ["AMS_DATA_DIR"] = str(cls._data_dir)
        os.environ["AMS_DB_PATH"] = str(cls._data_dir / "app.db")
        cls._forget_api_modules()

        from fastapi.testclient import TestClient
        from api import config
        from api import store
        import api.app as app_module

        # The guard that makes the isolation real rather than hoped for.
        if cls._data_dir.resolve() not in config.DATA_DIR.parents and config.DATA_DIR != cls._data_dir.resolve():
            raise AssertionError(
                f"the API was imported with DATA_DIR={config.DATA_DIR}, not {cls._data_dir}; "
                "this test would write fixtures into the real database")

        cls.client = TestClient(app_module.app)
        cls.client.__enter__()
        cls.store = store
        cls.config = config

        agent = fx.rich_agent()
        store.upsert_agent(agent["id"], agent)
        cls.agent_id = agent["id"]
        cls.campaign = fx.example_campaign()
        # Written straight to the row: the save route belongs to another
        # workstream and is not what this test is about.
        import sqlite3
        connection = sqlite3.connect(config.DB_PATH)
        connection.execute("UPDATE agents SET campaign=? WHERE id=?",
                           (json.dumps(cls.campaign), agent["id"]))
        connection.commit()
        connection.close()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls._tmp.cleanup()
        for key, value in cls._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        cls._forget_api_modules()

    def test_serves_the_whole_campaign(self):
        response = self.client.get(f"/api/agents/{self.agent_id}/campaign/export")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])
        body = response.text
        self.assertEqual(body.lower().count("<script"), 0)
        self.assertEqual(body.count('class="day"'), 14)
        for day in self.campaign["days"]:
            self.assertIn(day["date"], body)

    def test_sets_the_headers_a_downloaded_file_needs(self):
        response = self.client.get(
            f"/api/agents/{self.agent_id}/campaign/export?download=true")
        headers = response.headers
        self.assertIn("default-src 'none'", headers["content-security-policy"])
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertIn("attachment;", headers["content-disposition"])
        self.assertIn(".html", headers["content-disposition"])

    def test_a_missing_agent_is_a_404_json_detail(self):
        response = self.client.get("/api/agents/does-not-exist/campaign/export")
        self.assertEqual(response.status_code, 404)
        self.assertIn("detail", response.json())

    def test_an_agent_with_no_campaign_is_a_404_not_a_blank_document(self):
        agent = {**fx.sparse_agent(), "id": "fixture-no-campaign"}
        self.store.upsert_agent(agent["id"], agent)
        response = self.client.get(f"/api/agents/{agent['id']}/campaign/export")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "no campaign yet")


if __name__ == "__main__":
    unittest.main(verbosity=2)

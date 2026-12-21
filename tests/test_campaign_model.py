"""Contract tests for `api/campaign_model.py`.

Every date, name and number here comes from `tests/fixtures_campaign.py` and is
fictional. The rules under test are the ones the UI, the routes, the teaser
renderer and the export all depend on: exactly 14 consecutive local dates, a
settings object that cannot contradict itself, a day that cannot be published
with an impossible time, and a metric that can be `None` ("not checked") or `0`
("checked and zero") but never silently both.
"""

from __future__ import annotations

import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api import campaign_model as m  # noqa: E402
from tests import fixtures_campaign as fx  # noqa: E402


def settings(**overrides) -> dict:
    raw = {**fx.example_settings(), **overrides}
    return m.normalize_settings(raw, agents_area="Exampleville, TX")


def campaign(**overrides) -> dict:
    return fx.example_campaign(settings={**fx.example_settings(), **overrides})


def validate_with(days: list[dict], **settings_overrides) -> dict:
    raw = {"days": days, "audit": fx.raw_audit(), "strategy": fx.raw_strategy()}
    return m.validate_campaign(
        raw,
        agent_id="fixture-agent",
        agent_name="Test Agent (fixture)",
        settings=settings(**settings_overrides),
    )


def expects_error(case: unittest.TestCase, fragment: str, call):
    with case.assertRaises(m.CampaignError) as caught:
        call()
    case.assertIn(fragment.lower(), str(caught.exception).lower())


# --------------------------------------------------------------------------- #
# dates
# --------------------------------------------------------------------------- #

class DatesTest(unittest.TestCase):
    def test_fourteen_unique_consecutive_dates(self):
        dates = m.dates_for("2027-03-12")
        self.assertEqual(len(dates), 14)
        self.assertEqual(len(set(dates)), 14)
        first = date.fromisoformat(dates[0])
        for offset, iso in enumerate(dates):
            self.assertEqual(date.fromisoformat(iso), first + timedelta(days=offset))

    def test_spring_forward_does_not_skip_or_repeat(self):
        # 2027-03-14 is the US spring-forward date; crossing it must not move a
        # calendar day, only the wall clock.
        dates = m.dates_for("2027-03-10")
        self.assertIn("2027-03-14", dates)
        self.assertEqual(len(set(dates)), 14)
        for before, after in zip(dates, dates[1:]):
            self.assertEqual(date.fromisoformat(after) - date.fromisoformat(before),
                             timedelta(days=1))

    def test_fall_back_does_not_skip_or_repeat(self):
        dates = m.dates_for("2026-10-28")
        self.assertIn("2026-11-01", dates)
        self.assertEqual(len(set(dates)), 14)
        for before, after in zip(dates, dates[1:]):
            self.assertEqual(date.fromisoformat(after) - date.fromisoformat(before),
                             timedelta(days=1))

    def test_zone_abbreviation_changes_across_dst_but_dates_do_not(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        zone = ZoneInfo("America/Los_Angeles")
        spring = {datetime.fromisoformat(iso).replace(tzinfo=zone).strftime("%Z")
                  for iso in m.dates_for("2027-03-10")}
        self.assertEqual(spring, {"PST", "PDT"})
        fall = {datetime.fromisoformat(iso).replace(tzinfo=zone).strftime("%Z")
                for iso in m.dates_for("2026-10-28")}
        self.assertEqual(fall, {"PDT", "PST"})

    def test_weekday_name_matches_the_date(self):
        self.assertEqual(m.weekday_name("2027-03-14"), "Sunday")


# --------------------------------------------------------------------------- #
# settings
# --------------------------------------------------------------------------- #

class SettingsTest(unittest.TestCase):
    def test_bad_time_zone_is_rejected(self):
        expects_error(self, "IANA", lambda: settings(timeZone="Mars/Olympus"))

    def test_abbreviation_is_rejected(self):
        expects_error(self, "IANA", lambda: settings(timeZone="PST"))
        expects_error(self, "IANA", lambda: settings(timeZone="EST"))

    def test_utc_is_accepted(self):
        self.assertEqual(settings(timeZone="UTC")["timeZone"], "UTC")

    def test_legacy_browser_zone_is_canonicalized(self):
        self.assertEqual(settings(timeZone="Asia/Calcutta")["timeZone"], "Asia/Kolkata")

    def test_unknown_channel_is_rejected(self):
        expects_error(self, "unknown channel", lambda: settings(
            channels=["myspace"], primaryChannel="myspace"))

    def test_no_channel_is_rejected(self):
        expects_error(self, "at least one", lambda: settings(channels=[]))

    def test_primary_must_be_one_of_the_chosen_channels(self):
        expects_error(self, "primary channel", lambda: settings(
            channels=["facebook"], primaryChannel="instagram"))

    def test_primary_defaults_to_the_default_channel_when_omitted(self):
        raw = {**fx.example_settings(), "channels": ["instagram", "facebook"]}
        raw.pop("primaryChannel")
        merged = m.normalize_settings(raw)
        self.assertEqual(merged["primaryChannel"], "instagram")
        self.assertEqual(merged["secondaryChannel"], "facebook")

    def test_primary_defaults_to_first_chosen_channel(self):
        raw = {**fx.example_settings(), "channels": ["facebook", "email"]}
        raw.pop("primaryChannel")
        self.assertEqual(m.normalize_settings(raw)["primaryChannel"], "facebook")

    def test_second_channel_becomes_the_secondary(self):
        raw = {**fx.example_settings(), "channels": ["instagram", "facebook"]}
        raw.pop("secondaryChannel")
        self.assertEqual(m.normalize_settings(raw)["secondaryChannel"], "facebook")

    def test_a_single_channel_has_no_secondary(self):
        merged = settings(channels=["instagram"], primaryChannel="instagram")
        self.assertIsNone(merged["secondaryChannel"])
        self.assertEqual(merged["extraChannels"], [])

    def test_a_third_channel_is_kept_as_extra_not_promoted(self):
        merged = settings(channels=["instagram", "facebook", "youtube"],
                          primaryChannel="instagram", secondaryChannel="facebook")
        self.assertEqual(merged["secondaryChannel"], "facebook")
        self.assertEqual(merged["extraChannels"], ["youtube"])

    def test_more_than_three_channels_are_all_kept(self):
        chosen = ["instagram", "facebook", "linkedin", "email", "tiktok"]
        merged = settings(channels=chosen, primaryChannel="instagram",
                          secondaryChannel="linkedin")
        self.assertEqual(merged["channels"], chosen)
        self.assertEqual(merged["primaryChannel"], "instagram")
        self.assertEqual(merged["secondaryChannel"], "linkedin")
        self.assertEqual(merged["extraChannels"], ["facebook", "email", "tiktok"])

    def test_daily_minutes_bounds(self):
        self.assertEqual(settings(dailyMinutes=5)["dailyMinutes"], 5)
        self.assertEqual(settings(dailyMinutes=240)["dailyMinutes"], 240)
        expects_error(self, "between 5 and 240", lambda: settings(dailyMinutes=4))
        expects_error(self, "between 5 and 240", lambda: settings(dailyMinutes=241))
        expects_error(self, "whole number", lambda: settings(dailyMinutes="lots"))

    def test_recording_block_bounds_allow_zero(self):
        self.assertEqual(settings(recordingBlockMinutes=0)["recordingBlockMinutes"], 0)
        expects_error(self, "between 0 and 480", lambda: settings(recordingBlockMinutes=-1))

    def test_start_date_defaults_to_today_in_the_zone(self):
        raw = {**fx.example_settings()}
        raw.pop("startDate")
        merged = m.normalize_settings(raw)
        self.assertEqual(merged["startDate"], m.today_in(merged["timeZone"]))
        self.assertRegex(merged["startDate"], r"^\d{4}-\d{2}-\d{2}$")

    def test_start_date_must_be_iso(self):
        expects_error(self, "ISO date", lambda: settings(startDate="12 March 2027"))

    def test_area_falls_back_in_order(self):
        self.assertEqual(settings(area="")["area"], "Exampleville, TX")
        self.assertEqual(m.normalize_settings({}, agents_area="")["area"], "your service area")

    def test_handles_are_limited_to_chosen_channels(self):
        merged = settings(handles={"instagram": "@a", "tiktok": "@unused"})
        self.assertIn("instagram", merged["handles"])
        self.assertNotIn("tiktok", merged["handles"])


# --------------------------------------------------------------------------- #
# campaign validation
# --------------------------------------------------------------------------- #

class ValidateCampaignTest(unittest.TestCase):
    def test_the_fixture_validates(self):
        result = validate_with(fx.raw_days())
        self.assertEqual(len(result["days"]), 14)
        self.assertEqual(result["schemaVersion"], m.SCHEMA_VERSION)
        self.assertEqual([d["day"] for d in result["days"]], list(range(1, 15)))

    def test_missing_audit_and_strategy_do_not_raise_but_missing_fields_do(self):
        # Strategy carries required text; its absence is a real error rather
        # than a silently blank campaign.
        raw = {"days": fx.raw_days(), "audit": {}, "strategy": {}}
        expects_error(self, "audience", lambda: m.validate_campaign(
            raw, agent_id="a", agent_name="A", settings=settings()))

    def test_thirteen_days_is_rejected(self):
        days = fx.raw_days()[:13]
        expects_error(self, "exactly 14", lambda: validate_with(days))

    def test_fifteen_days_is_rejected(self):
        days = fx.raw_days() + [dict(fx.raw_days()[-1], id="day-15", day=15)]
        expects_error(self, "exactly 14", lambda: validate_with(days))

    def test_days_out_of_order_are_rejected(self):
        def swap(days):
            days[0]["day"], days[1]["day"] = 2, 1

        expects_error(self, "in order", lambda: validate_with(fx.days_with(swap)))

    def test_duplicate_day_ids_are_rejected(self):
        def duplicate(days):
            days[5]["id"] = days[4]["id"]

        expects_error(self, "duplicate day id", lambda: validate_with(fx.days_with(duplicate)))

    def test_publishing_day_without_a_placement_is_rejected(self):
        def strip(days):
            days[1]["placements"] = []

        expects_error(self, "needs at least one channel placement",
                      lambda: validate_with(fx.days_with(strip)))

    def test_work_day_with_a_placement_is_allowed_but_not_required(self):
        def add(days):
            days[0]["placements"] = [fx._placement(1, "instagram", "12:00", "Fixture caption")]

        result = validate_with(fx.days_with(add))
        self.assertEqual(len(result["days"][0]["placements"]), 1)

    def test_reel_with_no_scenes_is_rejected(self):
        def empty(days):
            days[1]["creative"]["scenes"] = []

        expects_error(self, "1-12 scenes", lambda: validate_with(fx.days_with(empty)))

    def test_reel_scene_without_spoken_words_is_rejected(self):
        def blank(days):
            days[1]["creative"]["scenes"][0]["spoken"] = "  "

        expects_error(self, "spoken", lambda: validate_with(fx.days_with(blank)))

    def test_carousel_needs_two_slides(self):
        def one(days):
            days[3]["creative"]["slides"] = days[3]["creative"]["slides"][:1]

        expects_error(self, "2-10 slides", lambda: validate_with(fx.days_with(one)))

    def test_work_day_needs_a_step(self):
        def empty(days):
            days[0]["creative"]["steps"] = []

        expects_error(self, "at least one step", lambda: validate_with(fx.days_with(empty)))

    def test_impossible_posting_times_are_rejected(self):
        for bad in ("24:10", "12:60", "25:00", "noon", "12:5"):
            def set_time(days, bad=bad):
                days[1]["placements"][0]["time"] = bad

            with self.subTest(bad=bad):
                expects_error(self, "posting time", lambda: validate_with(fx.days_with(set_time)))

    def test_valid_times_are_normalized(self):
        def set_time(days):
            days[1]["placements"][0]["time"] = "9:05"

        result = validate_with(fx.days_with(set_time))
        self.assertEqual(result["days"][1]["placements"][0]["time"], "09:05")

    def test_negative_and_tiny_minutes_are_rejected(self):
        for bad, fragment in ((-5, "between 5 and 300"), (4, "between 5 and 300"),
                              (301, "between 5 and 300")):
            def set_minutes(days, bad=bad):
                days[2]["minutes"] = bad

            with self.subTest(bad=bad):
                expects_error(self, fragment, lambda: validate_with(fx.days_with(set_minutes)))

    def test_unknown_format_is_rejected(self):
        def set_format(days):
            days[2]["format"] = "podcast"

        expects_error(self, "format", lambda: validate_with(fx.days_with(set_format)))

    def test_malformed_day_object_is_rejected(self):
        with self.assertRaises(m.CampaignError):
            validate_with(["not a day"] * 14)

    def test_a_day_number_that_is_not_a_number_is_rejected(self):
        def set_day(days):
            days[3]["day"] = "four"

        expects_error(self, "must be a number", lambda: validate_with(fx.days_with(set_day)))


class RedateTest(unittest.TestCase):
    def test_wrong_dates_are_corrected_from_settings(self):
        def wrong(days):
            for index, day in enumerate(days):
                day["date"] = (date(2026, 1, 1) + timedelta(days=index * 3)).isoformat()
                day["weekday"] = "Someday"

        result = validate_with(fx.days_with(wrong), startDate="2027-03-12")
        expected = m.dates_for("2027-03-12")
        self.assertEqual([d["date"] for d in result["days"]], expected)
        self.assertEqual(result["days"][0]["weekday"], m.weekday_name(expected[0]))
        self.assertNotEqual(result["days"][1]["weekday"], "Someday")

    def test_milestones_follow_the_corrected_dates(self):
        result = validate_with(fx.raw_days(), startDate="2027-03-12")
        by_day = {item["day"]: item["date"] for item in result["milestones"]}
        self.assertEqual(by_day, {3: "2027-03-14", 7: "2027-03-18",
                                  10: "2027-03-21", 14: "2027-03-25"})

    def test_an_unparseable_date_is_still_rejected(self):
        def bad(days):
            days[0]["date"] = "March the twelfth"

        expects_error(self, "ISO date", lambda: validate_with(fx.days_with(bad)))


# --------------------------------------------------------------------------- #
# preview fingerprint
# --------------------------------------------------------------------------- #

class FingerprintTest(unittest.TestCase):
    def setUp(self):
        self.campaign = fx.example_campaign()
        self.day = self.campaign["days"][1]  # a reel

    def test_stable_for_unchanged_content(self):
        first = m.preview_fingerprint("Test Agent (fixture)", self.day)
        second = m.preview_fingerprint("Test Agent (fixture)", self.day)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 16)

    def test_changes_when_the_hook_changes(self):
        before = m.preview_fingerprint("Test Agent (fixture)", self.day)
        edited = {**self.day, "creative": {**self.day["creative"],
                                           "hook": "A completely different opening line."}}
        self.assertNotEqual(before, m.preview_fingerprint("Test Agent (fixture)", edited))

    def test_does_not_change_when_only_a_caption_changes(self):
        before = m.preview_fingerprint("Test Agent (fixture)", self.day)
        placements = [dict(p, caption="An edited caption that never appears in the video.")
                      for p in self.day["placements"]]
        edited = {**self.day, "placements": placements}
        self.assertEqual(before, m.preview_fingerprint("Test Agent (fixture)", edited))

    def test_changes_with_the_agent_name(self):
        self.assertNotEqual(m.preview_fingerprint("One Name", self.day),
                            m.preview_fingerprint("Another Name", self.day))


class TeaserTest(unittest.TestCase):
    def test_every_format_produces_three_cards(self):
        campaign = fx.example_campaign()
        for day in campaign["days"]:
            with self.subTest(day=day["day"], fmt=day["format"]):
                cards = m.teaser_cards(day, "Test Agent (fixture)")
                self.assertEqual(len(cards), 3)
                self.assertEqual([c["label"] for c in cards], ["Opening", "One point", "Close"])

    def test_cards_are_short_enough_to_render(self):
        for day in fx.example_campaign()["days"]:
            for card in m.teaser_cards(day, "Test Agent (fixture)"):
                self.assertLessEqual(len(card["headline"]), 64)
                self.assertLessEqual(len(card["overlay"]), 46)


# --------------------------------------------------------------------------- #
# checkpoints
# --------------------------------------------------------------------------- #

class CheckpointTest(unittest.TestCase):
    def setUp(self):
        self.campaign = fx.example_campaign()

    def submit(self, raw):
        return m.normalize_checkpoint(raw, campaign=self.campaign)

    def test_a_measured_zero_is_kept_as_zero(self):
        result = self.submit({"day": 7, "metrics": [
            {"channel": "instagram", "reach": 0}]})
        self.assertEqual(result["metrics"][0]["reach"], 0)
        self.assertIsNot(result["metrics"][0]["reach"], None)

    def test_an_omitted_field_stays_none(self):
        result = self.submit({"day": 7, "metrics": [{"channel": "instagram", "reach": 10}]})
        row = result["metrics"][0]
        self.assertEqual(row["reach"], 10)
        for field in ("saves", "shares", "follows", "inquiries", "nonFollowerReach"):
            self.assertIsNone(row[field], field)

    def test_an_empty_string_is_the_same_as_omitted(self):
        result = self.submit({"day": 7, "metrics": [{"channel": "instagram", "reach": ""}]})
        self.assertIsNone(result["metrics"][0]["reach"])

    def test_a_negative_count_is_rejected(self):
        expects_error(self, "negative", lambda: self.submit(
            {"day": 7, "metrics": [{"channel": "instagram", "reach": -1}]}))

    def test_a_fractional_count_is_rejected(self):
        expects_error(self, "whole number", lambda: self.submit(
            {"day": 7, "metrics": [{"channel": "instagram", "saves": 2.5}]}))

    def test_a_fractional_duration_is_allowed(self):
        result = self.submit({"day": 7, "metrics": [
            {"channel": "instagram", "watchTimeSeconds": 12.5}]})
        self.assertEqual(result["metrics"][0]["watchTimeSeconds"], 12.5)

    def test_an_off_checkpoint_day_is_rejected(self):
        for day in (1, 2, 5, 8, 15):
            with self.subTest(day=day):
                expects_error(self, "results are collected on days",
                              lambda day=day: self.submit({"day": day}))

    def test_a_day_past_the_campaign_is_rejected(self):
        short = {**self.campaign, "days": self.campaign["days"][:5]}
        with self.assertRaises(m.CampaignError):
            m.normalize_checkpoint({"day": 14}, campaign=short)

    def test_an_unknown_channel_is_rejected(self):
        expects_error(self, "unknown metric channel", lambda: self.submit(
            {"day": 7, "metrics": [{"channel": "carrier-pigeon", "reach": 1}]}))

    def test_no_metrics_is_valid(self):
        result = self.submit({"day": 3, "observations": "Only observations this week."})
        self.assertEqual(result["metrics"], [])
        self.assertEqual(result["observations"], "Only observations this week.")


class CompareWindowsTest(unittest.TestCase):
    def current(self, **row):
        base = {"channel": "instagram", "postId": "p1", "reach": None, "saves": None,
                "follows": None, "inquiries": None, "shares": None, "profileVisits": None,
                "nonFollowerReach": None, "hoursLive": None, "watchTimeSeconds": None}
        base.update(row)
        return {"day": 10, "metrics": [base]}

    def test_zero_baseline_reports_no_rate_with_a_note(self):
        previous = self.current(reach=0)
        rows = [r for r in m.compare_windows(previous, self.current(reach=50))
                if r["metric"] == "reach"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["baseline"], 0)
        self.assertEqual(rows[0]["delta"], 50)
        self.assertIsNone(rows[0]["rate"])
        self.assertIn("zero", rows[0]["note"].lower())

    def test_missing_baseline_is_none(self):
        previous = self.current(reach=None)
        rows = [r for r in m.compare_windows(previous, self.current(reach=50))
                if r["metric"] == "reach"]
        self.assertIsNone(rows[0]["baseline"])
        self.assertIsNone(rows[0]["delta"])
        self.assertIsNone(rows[0]["rate"])
        self.assertIn("comparable", rows[0]["note"].lower())

    def test_no_previous_checkpoint_at_all(self):
        rows = [r for r in m.compare_windows(None, self.current(reach=50))
                if r["metric"] == "reach"]
        self.assertIsNone(rows[0]["baseline"])
        self.assertEqual(rows[0]["current"], 50)

    def test_positive_baseline_gives_the_correct_rate(self):
        rows = [r for r in m.compare_windows(self.current(reach=100), self.current(reach=150))
                if r["metric"] == "reach"]
        self.assertEqual(rows[0]["baseline"], 100)
        self.assertEqual(rows[0]["delta"], 50)
        self.assertEqual(rows[0]["rate"], 0.5)
        self.assertEqual(rows[0]["note"], "")

    def test_a_drop_is_negative_not_absolute(self):
        rows = [r for r in m.compare_windows(self.current(reach=200), self.current(reach=50))
                if r["metric"] == "reach"]
        self.assertEqual(rows[0]["delta"], -150)
        self.assertEqual(rows[0]["rate"], -0.75)

    def test_channels_are_never_summed(self):
        previous = {"day": 7, "metrics": [
            {"channel": "instagram", "postId": "", "reach": 100},
            {"channel": "facebook", "postId": "", "reach": 40},
        ]}
        current = {"day": 10, "metrics": [
            {"channel": "instagram", "postId": "", "reach": 150},
            {"channel": "facebook", "postId": "", "reach": 60},
        ]}
        rows = [r for r in m.compare_windows(previous, current) if r["metric"] == "reach"]
        self.assertEqual(len(rows), 2)
        self.assertEqual({r["channel"] for r in rows}, {"instagram", "facebook"})
        self.assertNotIn(190, [r["current"] for r in rows])
        self.assertNotIn(110, [r["baseline"] for r in rows])

    def test_a_missing_current_value_is_not_reported(self):
        rows = [r for r in m.compare_windows(self.current(reach=100), self.current(reach=None))
                if r["metric"] == "reach"]
        self.assertEqual(rows, [])


# --------------------------------------------------------------------------- #
# paths and locks
# --------------------------------------------------------------------------- #

class PathTest(unittest.TestCase):
    def test_path_is_locked_is_prefix_based_on_a_day_relative_path(self):
        self.assertTrue(m.path_is_locked(["creative"], ["creative", "hook"]))
        self.assertTrue(m.path_is_locked(["creative"], ["creative"]))
        self.assertFalse(m.path_is_locked(["creative"], ["placements", "0", "caption"]))
        # A sibling key that merely starts with the same letters is not locked.
        self.assertFalse(m.path_is_locked(["creative"], ["creativeAlt", "hook"]))

    def test_path_is_locked_accepts_dotted_deeper_prefixes(self):
        self.assertTrue(m.path_is_locked(["creative.scenes"],
                                         ["creative", "scenes", "0", "spoken"]))
        self.assertFalse(m.path_is_locked(["creative.scenes"], ["creative", "hook"]))

    def test_each_list_entry_is_its_own_prefix(self):
        # `["creative", "scenes"]` is two prefixes, not the single path
        # "creative.scenes": entries are listed separately.
        self.assertTrue(m.path_is_locked(["creative", "scenes"], ["creative", "hook"]))
        self.assertTrue(m.path_is_locked(["creative", "scenes"], ["scenes", "0"]))

    def test_a_campaign_rooted_path_is_not_path_is_locked_job(self):
        # `path_is_locked` compares day-relative paths; a campaign-rooted path
        # belongs to `campaign_path_locked`.
        locked = ["creative"]
        self.assertFalse(m.path_is_locked(locked, ["days", 7, "creative", "hook"]))

    def test_campaign_path_locked_strips_the_day_index(self):
        campaign = fx.example_campaign()
        # day-08 (index 7) locked its whole `creative` object.
        self.assertTrue(m.campaign_path_locked(campaign, ["days", 7, "creative", "hook"]))
        self.assertTrue(m.campaign_path_locked(campaign, ["days", 7, "creative", "cover"]))
        # Day 9 (index 8) is unlocked.
        self.assertFalse(m.campaign_path_locked(campaign, ["days", 8, "creative", "hook"]))
        # A non-creative field on day 8 is outside the lock.
        self.assertFalse(m.campaign_path_locked(campaign, ["days", 7, "placements", 0, "caption"]))

    def test_campaign_path_locked_ignores_paths_outside_a_day(self):
        campaign = fx.example_campaign()
        self.assertFalse(m.campaign_path_locked(campaign, ["days"]))
        self.assertFalse(m.campaign_path_locked(campaign, ["settings", "notes"]))
        self.assertFalse(m.campaign_path_locked(campaign, ["days", 99, "creative", "hook"]))
        self.assertFalse(m.campaign_path_locked(campaign, ["days", "7", "creative", "hook"]))

    def test_day_is_locked_path_is_the_same_check_without_stripping(self):
        campaign = fx.example_campaign()
        self.assertTrue(m.day_is_locked_path(campaign, 7, ["creative", "hook"]))
        self.assertFalse(m.day_is_locked_path(campaign, 7, ["placements", 0, "caption"]))
        self.assertFalse(m.day_is_locked_path(campaign, 8, ["creative", "hook"]))
        self.assertFalse(m.day_is_locked_path(campaign, 99, ["creative"]))
        self.assertFalse(m.day_is_locked_path(campaign, -1, ["creative"]))

    def test_stray_dots_are_stripped_from_lock_entries(self):
        campaign = fx.example_campaign()
        campaign["days"][2]["locked"] = [".creative.", "..day."]
        self.assertTrue(m.day_is_locked_path(campaign, 2, ["creative", "hook"]))
        self.assertTrue(m.campaign_path_locked(campaign, ["days", 2, "creative", "hook"]))

    def test_an_empty_or_dot_only_entry_locks_nothing(self):
        campaign = fx.example_campaign()
        for entry in ("", " ", ".", "..", None):
            with self.subTest(entry=entry):
                campaign["days"][2]["locked"] = [entry]
                self.assertFalse(m.day_is_locked_path(campaign, 2, ["creative", "hook"]))
                self.assertFalse(m.day_is_locked_path(campaign, 2, ["objective"]))
                # and an empty path is never locked either
                self.assertFalse(m.path_is_locked([entry], []))

    def test_an_unlocked_day_is_never_locked(self):
        campaign = fx.example_campaign()
        self.assertFalse(m.day_is_locked_path(campaign, 0, ["creative", "hook"]))
        self.assertFalse(m.day_is_locked_path(campaign, 0, ["anything"]))

    def test_set_path_refuses_to_create_keys(self):
        campaign = fx.example_campaign()
        self.assertFalse(m.set_path(campaign, ["days", 0, "inventedKey"], "x"))
        self.assertFalse(m.set_path(campaign, ["inventedTopLevel"], "x"))
        self.assertNotIn("inventedKey", campaign["days"][0])
        self.assertNotIn("inventedTopLevel", campaign)

    def test_set_path_refuses_to_create_indexes(self):
        campaign = fx.example_campaign()
        self.assertFalse(m.set_path(campaign, ["days", 99, "objective"], "x"))
        self.assertFalse(m.set_path(campaign, ["days", 7, "creative", "scenes", 99, "spoken"], "x"))
        self.assertFalse(m.set_path(campaign, ["days", -1, "objective"], "x"))

    def test_set_path_writes_an_existing_key(self):
        campaign = fx.example_campaign()
        # Day 2 is a reel, so it really has a `creative.hook`.
        self.assertTrue(m.set_path(campaign, ["days", 1, "creative", "hook"], "A new hook."))
        self.assertEqual(campaign["days"][1]["creative"]["hook"], "A new hook.")

    def test_set_path_refuses_a_key_that_does_not_exist_for_that_format(self):
        # A carousel has no `hook`; adding one would change the shape.
        campaign = fx.example_campaign()
        self.assertFalse(m.set_path(campaign, ["days", 7, "creative", "hook"], "nope"))
        self.assertNotIn("hook", campaign["days"][7]["creative"])

    def test_set_path_refuses_an_empty_path(self):
        self.assertFalse(m.set_path({"a": 1}, [], 2))

    def test_resolve_path_tells_missing_from_null(self):
        self.assertIs(m.resolve_path({"a": None}, ["a"]), None)
        self.assertTrue(m.resolve_path({"a": None}, ["b"]) is not None)
        self.assertTrue(m.resolve_path({"a": None}, ["a", "b"]) is not None)


# --------------------------------------------------------------------------- #
# progress
# --------------------------------------------------------------------------- #

class ProgressTest(unittest.TestCase):
    def test_counts_days_and_tasks_separately(self):
        campaign = fx.example_campaign()
        campaign["days"][0]["status"] = "done"
        campaign["days"][1]["status"] = "skipped"
        campaign["days"][2]["status"] = "done"
        result = m.progress_of(campaign)
        self.assertEqual(result["daysDone"], 2)
        self.assertEqual(result["daysSkipped"], 1)
        self.assertEqual(result["daysTotal"], 14)

        tasks_total = sum(len(day.get("checklist") or []) for day in campaign["days"])
        tasks_done = sum(1 for day in campaign["days"] for item in (day.get("checklist") or [])
                         if item.get("done"))
        self.assertEqual(result["tasksTotal"], tasks_total)
        self.assertEqual(result["tasksDone"], tasks_done)
        # A skipped day's tasks are not counted as done.
        self.assertLess(result["tasksDone"], result["tasksTotal"])

    def test_an_empty_campaign_counts_zero_of_zero(self):
        result = m.progress_of({"days": []})
        self.assertEqual(result, {"daysDone": 0, "daysSkipped": 0, "daysTotal": 0,
                                  "tasksDone": 0, "tasksTotal": 0})


# --------------------------------------------------------------------------- #
# the shared vocabulary the rest of the app renders
# --------------------------------------------------------------------------- #

class VocabularyTest(unittest.TestCase):
    def test_every_label_table_covers_its_token_list(self):
        self.assertEqual(set(m.CHANNEL_LABELS), set(m.CHANNELS))
        self.assertEqual(set(m.FORMAT_LABELS), set(m.FORMATS))
        self.assertEqual(len(m.PREVIEW_STATES), 6)
        self.assertEqual(m.REVIEW_DAYS, (3, 7, 10, 14))

    def test_metric_fields_exclude_the_note_column(self):
        self.assertNotIn("notes", m.METRIC_FIELDS)
        self.assertIn("hoursLive", m.METRIC_FIELDS)
        self.assertNotIn("hoursLive", m.METRIC_COUNT_FIELDS)
        self.assertNotIn("watchTimeSeconds", m.METRIC_COUNT_FIELDS)
        self.assertIn("reach", m.METRIC_COUNT_FIELDS)


if __name__ == "__main__":
    unittest.main(verbosity=2)

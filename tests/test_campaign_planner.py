import copy
import json
import unittest
from unittest.mock import patch

from fixtures_campaign import example_settings_validated, raw_audit, raw_days, raw_strategy, rich_agent


class BatchBudgetTests(unittest.TestCase):
    def test_long_audit_and_outline_fit_without_losing_current_day_details(self):
        from api import campaign_planner as planner

        record = rich_agent()
        settings = example_settings_validated()
        days = raw_days()
        for day in days:
            if day['day'] in planner.campaign_model.REVIEW_DAYS:
                day['checklist'].insert(
                    0, {'text': 'Review the results and note the next test'})
        audit = raw_audit()
        audit['channels'] = [
            {**audit['channels'][0], 'channel': channel, 'observed': 'Observation. ' * 38,
             'strength': 'Strength. ' * 40, 'gap': 'Gap. ' * 80, 'nextAction': 'Action. ' * 50}
            for channel in ('instagram', 'facebook', 'youtube', 'linkedin', 'tiktok', 'website')
        ]
        outline = [
            {'day': day['day'], 'format': day['format'], 'minutes': day['minutes'],
             'channels': [p['channel'] for p in day['placements']],
             'objective': 'Detailed objective. ' * 12, 'note': 'Continuity note. ' * 14}
            for day in days
        ]
        original_audit, original_outline = copy.deepcopy((audit, outline))
        batches = []

        def respond(messages, **kwargs):
            self.assertLessEqual(len(planner._dumps(messages)), planner.MAX_PROMPT_CHARS)
            body = messages[1]['content']
            context = json.loads(body.split('<outline>\n')[1].split('\n</outline>')[0])
            first = len(batches) * planner.BATCH_SIZE
            last = first + planner.BATCH_SIZE
            self.assertEqual(context[first:last], outline[first:last])
            self.assertEqual([row['format'] for row in context], [row['format'] for row in outline])
            batches.append(context)
            return json.dumps({'days': days[first:last]})

        with patch.object(planner.gateway, 'chat', side_effect=respond):
            result = planner._generate_days(record, audit, raw_strategy(), outline, settings, ['presence'], None)

        self.assertEqual([day['day'] for day in result], list(range(1, 15)))
        self.assertNotIn('note', batches[0][-1])
        self.assertEqual(audit, original_audit)
        self.assertEqual(outline, original_outline)

    def test_final_trim_compacts_a_large_audit_enough_to_fit(self):
        from api import campaign_planner as planner

        record = rich_agent()
        settings = example_settings_validated()
        days = raw_days()
        for day in days:
            if day['day'] in planner.campaign_model.REVIEW_DAYS:
                day['checklist'].insert(
                    0, {'text': 'Review the results and note the next test'})
        audit = raw_audit()
        audit['channels'] = [
            {**audit['channels'][0], 'channel': channel,
             'observed': 'Observed detail. ' * 35, 'gap': 'Gap detail. ' * 35,
             'nextAction': 'Next action. ' * 30}
            for channel in ('instagram', 'facebook', 'youtube', 'linkedin',
                            'tiktok', 'website', 'email', 'in-person')
        ]
        outline = [
            {'day': day['day'], 'format': day['format'], 'minutes': day['minutes'],
             'channels': [p['channel'] for p in day['placements']],
             'objective': 'Detailed objective. ' * 12, 'note': 'Continuity. ' * 12}
            for day in days
        ]
        captured = []

        def respond(messages, **kwargs):
            first = len(captured) * planner.BATCH_SIZE
            captured.append(messages)
            return json.dumps({'days': days[first:first + planner.BATCH_SIZE]})

        with patch.object(planner.gateway, 'chat', side_effect=respond):
            result = planner._generate_days(
                record, audit, raw_strategy(), outline, settings, ['presence'], None)

        self.assertEqual([day['day'] for day in result], list(range(1, 15)))
        self.assertTrue(all(len(planner._dumps(messages)) <= planner.MAX_PROMPT_CHARS
                            for messages in captured))


class JsonReplyTests(unittest.TestCase):
    def test_invalid_escaped_apostrophe_is_recovered(self):
        from api import campaign_planner as planner

        parsed = planner._parse_json(r'''{"summary":"Katie\'s plan"}''', 'plan')

        self.assertEqual(parsed, {'summary': "Katie's plan"})

    def test_valid_encoded_backslash_before_apostrophe_is_preserved(self):
        from api import campaign_planner as planner

        parsed = planner._parse_json(r'''{"path":"C:\\'s"}''', 'plan')

        self.assertEqual(parsed, {'path': "C:\\'s"})

    def test_leadin_literal_newline_and_trailing_comma_are_recovered(self):
        from api import campaign_planner as planner

        reply = 'Here is the object:\n{"summary":"line one\nline two",}'
        parsed = planner._parse_json(reply, 'plan')

        self.assertEqual(parsed, {'summary': 'line one\nline two'})

    def test_repairable_reply_does_not_spend_a_second_model_call(self):
        from api import campaign_planner as planner

        reply = r'''{"name":"Katie\'s"}'''
        with patch.object(planner, '_ask', return_value=reply) as ask:
            result = planner._ask_json([], 'plan', lambda data: data)

        self.assertEqual(result, {'name': "Katie's"})
        self.assertEqual(ask.call_count, 1)

    def test_incomplete_json_is_still_rejected(self):
        from api import campaign_planner as planner

        with self.assertRaisesRegex(ValueError, 'not a JSON object'):
            planner._parse_json('{"audit": {', 'plan')


class OutlineContractTests(unittest.TestCase):
    def setUp(self):
        from api import campaign_planner as planner

        self.planner = planner
        self.settings = example_settings_validated()
        self.outline = [
            {'day': day['day'], 'format': day['format'], 'minutes': day['minutes'],
             'channels': [p['channel'] for p in day['placements']],
             'objective': day['objective'], 'note': ''}
            for day in raw_days()
        ]

    def test_total_minutes_cannot_exceed_fourteen_day_capacity(self):
        capacity = self.settings['dailyMinutes'] * self.planner.campaign_model.DAY_COUNT
        self.assertGreater(sum(day['minutes'] for day in self.outline), capacity)

        with self.assertRaisesRegex(ValueError, f'over the {capacity}-minute budget'):
            self.planner._shape_outline(self.outline, self.settings, 'restart')

    def test_outline_at_capacity_is_accepted(self):
        self.outline[0]['minutes'] -= 5

        shaped = self.planner._shape_outline(self.outline, self.settings, 'restart')

        self.assertEqual(sum(day['minutes'] for day in shaped),
                         self.settings['dailyMinutes'] * 14)

    def test_tomorrow_promise_before_work_day_is_rejected(self):
        days = [{'day': 4, 'format': 'carousel',
                 'creative': {'caption': 'Tomorrow I will show the next step.'}}]
        outline = [
            {'day': 4, 'format': 'carousel'},
            {'day': 5, 'format': 'work'},
        ]

        issues = self.planner._cross_reference_issues(days, outline)

        self.assertIn('day 5 is work-only', issues[0])

    def test_next_episode_without_tomorrow_is_not_a_broken_promise(self):
        days = [{'day': 4, 'format': 'carousel',
                 'creative': {'caption': 'The next episode covers the next step.'}}]
        outline = [{'day': 4, 'format': 'carousel'}, {'day': 5, 'format': 'work'}]

        self.assertEqual(self.planner._cross_reference_issues(days, outline), [])

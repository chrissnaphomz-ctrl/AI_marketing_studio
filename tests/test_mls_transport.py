"""A stalled MLS socket must cost one query, not the whole record.

`urllib` wraps the connect and the header phase in `URLError`, but a timeout that
happens while the body is being read arrives as a bare `TimeoutError`, which is not a
`URLError`. Before this was handled, one 90 s stall escaped every caller, including the
`_safe_search` that exists to turn a failed query into a warning, and discarded a
complete closed-sales pull (a real run, 2026-12-23).

The `api` imports sit inside the test methods for the same reason as
`test_agent_dedupe`: importing `api.config` at collection time would bind the real
`data/` directory before `test_campaign_export` can point the app at a throw-away one.
"""

import unittest
from unittest import mock


class _Stalled:
    """A response whose body never arrives."""

    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        raise TimeoutError("The read operation timed out")


class MlsTransportTest(unittest.TestCase):
    def test_a_stalled_body_is_an_mls_error_not_a_bare_timeout(self):
        from api import mls

        with mock.patch("urllib.request.urlopen", return_value=_Stalled()):
            with self.assertRaises(mls.MlsError) as caught:
                mls.post("/v2/MLSSearch", {"size": 1}, "key", timeout=90)
        self.assertIn("within 90 s", str(caught.exception))

    def test_a_stalled_query_becomes_a_warning_and_the_pull_continues(self):
        from api import agent

        budget = agent._Budget(20)
        stats: dict = {"responded": 0, "errors": []}
        with mock.patch("urllib.request.urlopen", return_value=_Stalled()):
            body = agent._safe_search({"size": 1}, budget, stats)
        # Not an exception, an empty answer plus the reason: the keys that did answer
        # still get to build the record.
        self.assertEqual(body, {})
        self.assertEqual(stats["responded"], 0)
        self.assertEqual(len(stats["errors"]), 1)
        self.assertIn("did not finish answering", stats["errors"][0])


if __name__ == "__main__":
    unittest.main()

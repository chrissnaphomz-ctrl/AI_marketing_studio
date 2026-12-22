import importlib
import os
import unittest
from unittest import mock


class ResearchConfigTests(unittest.TestCase):
    def _reload_config(self, address: str):
        with mock.patch.dict(os.environ, {"SEARXNG_URL": address}, clear=False):
            from api import config

            return importlib.reload(config)

    def tearDown(self):
        from api import config

        importlib.reload(config)

    def test_render_hostname_uses_https(self):
        config = self._reload_config("ai-marketing-studio-search.onrender.com")
        self.assertEqual(
            config.SEARXNG_URL,
            "https://ai-marketing-studio-search.onrender.com",
        )

    def test_local_hostport_uses_http(self):
        config = self._reload_config("searxng:8080")
        self.assertEqual(config.SEARXNG_URL, "http://searxng:8080")

    def test_research_timeout_is_available_to_mcp_search(self):
        config = self._reload_config("http://127.0.0.1:8888/")
        self.assertGreaterEqual(config.RESEARCH_TIMEOUT_S, 5)
        self.assertEqual(config.SEARXNG_URL, "http://127.0.0.1:8888")


if __name__ == "__main__":
    unittest.main()

import importlib
import os
import unittest
from unittest import mock


class ResearchConfigTests(unittest.TestCase):
    def _reload_config(self, address: str | None):
        environment = {"SEARXNG_URL": address} if address is not None else {}
        with mock.patch.dict(os.environ, environment, clear=True):
            from api import config

            return importlib.reload(config)

    def tearDown(self):
        from api import config

        importlib.reload(config)

    def test_render_search_hostname_uses_https(self):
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


class ResearchProviderTests(unittest.TestCase):
    def test_monid_search_runs_inside_api_when_searxng_is_absent(self):
        from api import mcp_web

        payload = {
            "results": [{
                "title": "Celsie Solon Realtor",
                "url": "https://www.instagram.com/southernca_realtor/",
                "description": "Celsie Solon, Southern California Realtor",
            }],
        }
        with (
            mock.patch.object(mcp_web.config, "SEARXNG_URL", None),
            mock.patch.object(mcp_web.monid, "run", return_value=payload) as run,
        ):
            result = mcp_web.web_search("Celsie Solon realtor", 5)

        self.assertEqual(result["results"][0]["url"], payload["results"][0]["url"])
        run.assert_called_once_with(
            "context.dev",
            "/web/search",
            {"body": {"query": "Celsie Solon realtor", "numResults": 5, "country": "us"}},
        )

    def test_searxng_and_monid_run_together_when_configured(self):
        from api import mcp_web

        searxng = {
            "query": "agent",
            "results": [{"title": "SearX", "url": "https://example.com/a", "snippet": "", "engines": ["bing"]}],
            "unresponsiveEngines": [],
        }
        monid = {
            "query": "agent",
            "results": [{"title": "Monid", "url": "https://example.com/b", "snippet": "", "engines": ["context.dev"]}],
            "unresponsiveEngines": [],
        }
        with (
            mock.patch.object(mcp_web.config, "SEARXNG_URL", "http://searxng:8080"),
            mock.patch.object(mcp_web, "_searxng_search", return_value=searxng) as search,
            mock.patch.object(mcp_web, "_monid_search", return_value=monid) as monid_search,
        ):
            result = mcp_web.web_search("agent", 4)

        self.assertEqual(
            {item["url"] for item in result["results"]},
            {"https://example.com/a", "https://example.com/b"},
        )
        search.assert_called_once_with("agent", 4, "general", None)
        monid_search.assert_called_once_with("agent", 4)


if __name__ == "__main__":
    unittest.main()

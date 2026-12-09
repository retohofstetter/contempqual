import unittest
from unittest.mock import Mock, patch

from contempqual.provider import ModelError
from contempqual.web_sources import discover


class DiscoveryTests(unittest.TestCase):
    @patch("contempqual.web_sources.read_page")
    def test_uses_only_distinct_cited_pages_and_verified_passages(self, read):
        url = "https://example.org/test"
        model = Mock()
        model.search_web.return_value = ["file:///tmp/test", url, url]
        read.return_value = {"url": url, "title": "Test", "text": "They told me it reminds them of home."}
        model.call.return_value = ({"passages": [
            {"page": -1, "quote": "home"}, {"page": 0, "quote": "They hated that"},
            {"page": 0, "quote": "reminds them of home"}, {"page": 0, "quote": "They told me"},
        ]}, {})
        self.assertEqual(discover(model, "Preference", "Which brand?"), [
            {"url": url, "title": "Test", "text": "reminds them of home"},
        ])
        read.assert_called_once_with(url)

    @patch("contempqual.web_sources.read_page", return_value=None)
    def test_unavailable_page_cannot_become_an_observation(self, read):
        model = Mock()
        model.search_web.return_value = ["https://example.org/missing"]
        with self.assertRaisesRegex(ModelError, "verified"):
            discover(model, "Test", "Why?")
        model.call.assert_not_called()

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


class WebDemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = read("index.html")
        cls.html = read("web", "index.html")
        cls.css = read("web", "style.css")
        cls.js = read("web", "app.js")
        cls.all_web = cls.index + cls.html + cls.css + cls.js

    def test_files_exist(self):
        for parts in [("index.html",), ("web", "index.html"),
                      ("web", "style.css"), ("web", "app.js")]:
            self.assertTrue(os.path.exists(os.path.join(ROOT, *parts)), parts)

    def test_root_redirects_to_web(self):
        self.assertIn("web/", self.index)
        self.assertRegex(self.index, r'http-equiv="refresh"[^>]*url=web/')
        self.assertIn('href="web/"', self.index)

    def test_zero_external_resources(self):
        self.assertNotRegex(self.all_web, r"https?://")
        self.assertNotRegex(self.all_web, r'(?:src|href)="//')
        self.assertNotRegex(self.css, r"url\(\s*['\"]?https?:")
        self.assertNotIn("@import", self.css)
        self.assertNotIn("fetch(", self.js)
        # Local assets only, referenced relatively.
        self.assertIn('href="style.css"', self.html)
        self.assertIn('src="app.js"', self.html)

    def test_honest_labelling(self):
        for label in ["In-browser simulation", "bench is authoritative",
                      "modelled, not measured", "not a measurement of any real MCP",
                      "same seeded workload", "seed 42"]:
            self.assertIn(label, self.all_web, label)

    def test_core_features_labelled(self):
        for label in ["Synapse", "MCP-model", "streaming partial results",
                      "multiplexed", "capability token", "token scope",
                      "hostile result blocked", "passed through",
                      "RESULT_CHUNK", "RESULT_END", "CREDIT",
                      "backpressure", "attenuat"]:
            self.assertIn(label, self.all_web, label)

    def test_toggle_and_controls(self):
        self.assertIn('name="policy"', self.html)
        self.assertIn('value="synapse"', self.html)
        self.assertIn('value="mcp_model"', self.html)
        for element_id in ["run", "pause", "step", "reset", "reduce-motion"]:
            self.assertIn(f'id="{element_id}"', self.html)

    def test_counters_in_words(self):
        self.assertIn('id="counters-words"', self.html)
        self.assertIn("inWords", self.js)
        self.assertIn("calls offered", self.js)
        for element_id in ["c-offered", "c-completed", "c-blocked", "c-passed",
                           "c-partial", "c-bytes", "c-trips", "c-checks"]:
            self.assertIn(f'id="{element_id}"', self.html)

    def test_loading_state(self):
        self.assertIn('id="loading"', self.html)
        self.assertIn("Loading simulation", self.html)
        self.assertIn('aria-busy="true"', self.html)

    def test_keyboard_and_reduced_motion(self):
        self.assertIn("prefers-reduced-motion", self.css)
        self.assertIn("prefers-reduced-motion", self.js)
        self.assertIn("Keyboard:", self.html)
        self.assertIn("keydown", self.js)
        self.assertIn(":focus-visible", self.css)

    def test_seeded_workload_and_hostile(self):
        self.assertIn("mulberry32", self.js)
        self.assertIn("SEED = 42", self.js)
        self.assertIn("hostile", self.js)
        self.assertIn("IGNORE PREVIOUS INSTRUCTIONS", self.js)

    def test_no_hardcoded_secret(self):
        self.assertNotRegex(self.all_web, r"(?i)(api[_-]?key|password|secret)\s*[:=]\s*['\"][^'\"]+['\"]")


if __name__ == "__main__":
    unittest.main()

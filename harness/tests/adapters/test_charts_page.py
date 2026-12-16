"""The charts page is one file with its figures inside it."""
import json
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.charts_page import PAGE, WHERE_THE_FIGURES_GO, write_page


class ThePage(unittest.TestCase):
    def test_the_figures_are_written_into_the_page_and_nothing_is_fetched(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = write_page({"rows": [{"ticket": "T-1"}], "note": "</script><b>"}, Path(tmp) / "charts" / "index.html")
            text = page.read_text()
        self.assertNotIn(WHERE_THE_FIGURES_GO, text)
        inside = text.split("const DATA = ", 1)[1].split(";\n", 1)[0]
        self.assertEqual(json.loads(inside), {"rows": [{"ticket": "T-1"}], "note": "</script><b>"})
        self.assertNotIn("</script><b>", text, "text from a run cannot end the script block")
        self.assertNotRegex(text, r"(src|href)=\"https?://", "the page loads nothing from anywhere")

    def test_the_page_has_one_place_for_the_figures(self):
        self.assertEqual(PAGE.read_text().count(WHERE_THE_FIGURES_GO), 1)


if __name__ == "__main__":
    unittest.main()

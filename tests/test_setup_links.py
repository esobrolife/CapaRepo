"""Exercise the mount helpers in a temporary folder."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import setup_links


class ExternalTrackingTests(unittest.TestCase):
    def test_marker_follows_the_selected_bundles(self):
        with TemporaryDirectory() as tmp:
            capa = Path(tmp)
            marker = capa / "external-tracking"
            setup_links.mark_external_tracking(capa, False)
            self.assertFalse(marker.exists())
            setup_links.mark_external_tracking(capa, True)
            setup_links.mark_external_tracking(capa, True)
            self.assertTrue(marker.is_file())
            setup_links.mark_external_tracking(capa, False)
            self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()

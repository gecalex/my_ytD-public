import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from my_ytd.infrastructure import yt_dlp_runner
from my_ytd.presentation.views import settings_view


def test_quality_options_match_runner_heights():
    assert tuple(settings_view.QUALITY_OPTIONS) == tuple(
        yt_dlp_runner._QUALITY_HEIGHTS.keys()
    )

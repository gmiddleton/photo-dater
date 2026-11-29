"""Entry point for the macOS app bundle (built by mac/build-mac.sh)."""
import sys

import photo_dater
import photo_dater_gui  # noqa: F401  - make sure the window code is bundled

sys.exit(photo_dater.entry_point())

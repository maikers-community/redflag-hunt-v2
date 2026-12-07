"""``python -m redflag <story_path>``. The ``./run`` wrapper is the supported entry point."""

import sys

from redflag.cli import main

sys.exit(main())

import os
import sys

ROOT_DIR = os.path.abspath(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT_DIR, "src"))

from dep_events_hub.snapshot import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())

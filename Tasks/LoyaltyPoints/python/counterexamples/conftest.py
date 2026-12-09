# Tests here import the code from python/, one level up.
#
# LOYALTY_CODE=<dir> imports loyalty.py and store.py from that folder instead:
# run_test.sh puts another version of the code there (e.g. the code before a
# PR), so a test can be checked against it without touching python/.
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if os.environ.get("LOYALTY_CODE"):
    sys.path.insert(0, os.environ["LOYALTY_CODE"])

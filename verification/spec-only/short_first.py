"""The frozen tests in the order of their length, for runs that stop at the first failure. Written by Claude on
2026-12-28 for rtl_edits.py; DRY_RUN names the file with the lengths (python test/spec_dry_run.py > file)."""
import os
import re

import test_spec_only_chip as t

sizes = dict(re.findall(r"^(test_\w+) +(\d+) clocks", open(os.environ["DRY_RUN"]).read(), re.M))
for name in sorted(sizes, key=lambda n: ("random_programs" in n, int(sizes[n]))):
    globals()[name] = getattr(t, name)

"""Print the CHANGELOG.md section for a version, used by the release workflow."""

import re
import sys
from pathlib import Path

version = sys.argv[1]
changelog = Path(__file__).parent.parent.joinpath('CHANGELOG.md').read_text()
match = re.search(rf'^## v{re.escape(version)}\b.*?\n(.*?)(?=^## |\Z)', changelog, re.MULTILINE | re.DOTALL)
if match is None:
    sys.exit(f'No changelog entry for version {version}')
print(match.group(1).strip())

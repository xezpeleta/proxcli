"""The built website in docs/ must be complete."""

import re
from pathlib import Path

DOCS = Path(__file__).parent.parent / "docs"


def test_files_of_the_page_exist():
    page = (DOCS / "index.html").read_text(encoding="utf-8")
    files = re.findall(r'(?:src|href)="\./([^"]+)"', page)
    assert any(f.endswith(".js") for f in files)
    assert [f for f in files if not (DOCS / f).is_file()] == []

"""Check that every "Show the code" panel still matches its notebook.

From the repository folder:   uv run python workbench/check_code_shown.py

For each entry in code_shown.py, the code must appear line for line, in one run of lines, inside a code cell that
sits under the entry's part heading ("## Part ...") in its notebook. Prints one line per panel and a total, and exits
with 1 when any panel fails.
"""
import json
import sys
from pathlib import Path

from code_shown import CODE

ROOT = Path(__file__).resolve().parent.parent


def cells_by_part(notebook):
    """The code cells of a notebook, each with the part heading it sits under."""
    part, found = None, []
    for cell in json.loads(notebook.read_text())["cells"]:
        source = "".join(cell["source"])
        if cell["cell_type"] == "markdown":
            for line in source.splitlines():
                if line.startswith("## "):
                    part = line[3:].strip()
        elif cell["cell_type"] == "code":
            found.append((part, [line.rstrip() for line in source.splitlines()]))
    return found


def inside(lines, cell_lines):
    """True when lines appear in cell_lines in order, one after another."""
    n = len(lines)
    return any(cell_lines[i:i + n] == lines for i in range(len(cell_lines) - n + 1))


failed = 0
for key, (path, part, code) in CODE.items():
    lines = [line.rstrip() for line in code.strip("\n").splitlines()]
    notebook = ROOT / path
    ok = notebook.exists() and any(
        cell_part == part and inside(lines, cell_lines) for cell_part, cell_lines in cells_by_part(notebook)
    )
    failed += not ok
    print(f"{'✅' if ok else '❌'} {key}: {path}, {part}")

print(f"{len(CODE) - failed} of {len(CODE)} panels match their notebooks")
sys.exit(1 if failed else 0)

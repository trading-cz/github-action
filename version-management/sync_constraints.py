# /// script
# requires-python = ">=3.11"
# dependencies = ["tomlkit>=0.13", "packaging"]
# ///
"""Sync central version-management files into a microservice repo.

Run from the repo root (or pass --project DIR):
    uv run --script <path>/sync_constraints.py [--check]

Writes [tool.uv] constraint-dependencies into pyproject.toml and .python-version.
--check changes nothing and exits 1 if either would change.
"""

import argparse
import sys
from pathlib import Path

import tomlkit
from packaging.specifiers import SpecifierSet

CENTRAL = Path(__file__).resolve().parent  # constraints.txt and python-version live next to this script

ap = argparse.ArgumentParser()
ap.add_argument("--project", type=Path, default=Path.cwd(), help="repo root (default: current directory)")
ap.add_argument("--check", action="store_true")
args = ap.parse_args()

pyproject = args.project / "pyproject.toml"
py_file = args.project / ".python-version"

constraints = [line.split("#", 1)[0].strip() for line in (CENTRAL / "constraints.txt").read_text().splitlines()]
constraints = [c for c in constraints if c]

old_text = pyproject.read_text()
doc = tomlkit.parse(old_text)
arr = tomlkit.array()
arr.multiline(True)
arr.extend(constraints)
tool = doc.setdefault("tool", tomlkit.table(is_super_table=True))
tool.setdefault("uv", tomlkit.table())["constraint-dependencies"] = arr
new_text = tomlkit.dumps(doc)

new_py = (CENTRAL / "python-version").read_text().strip() + "\n"
requires = doc.get("project", {}).get("requires-python")
if requires and not SpecifierSet(str(requires)).contains(new_py.strip(), prereleases=True):
    sys.exit(f"central python-version {new_py.strip()} does not satisfy requires-python '{requires}' in {pyproject}")
old_py = py_file.read_text() if py_file.exists() else None

if args.check:
    if new_text != old_text or new_py != old_py:
        sys.exit("out of date: run the sync-constraints workflow")
    sys.exit(0)

pyproject.write_text(new_text)
py_file.write_text(new_py)
print(f"{pyproject}: {'updated' if new_text != old_text else 'unchanged'} ({len(constraints)} constraints)")
print(f"{py_file}: {'updated' if new_py != old_py else 'unchanged'} (python {new_py.strip()})")

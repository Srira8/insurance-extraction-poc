#!/usr/bin/env python3
"""Exit non-zero if any ground-truth YAML has a TODO value or fails Acord25 validation."""
import sys
from pathlib import Path

import yaml
from pydantic import ValidationError

ROOT = Path(__file__).parent.parent
GROUND_TRUTH_DIR = ROOT / "data" / "ground_truth"

sys.path.insert(0, str(ROOT))
from src.schema import Acord25, load_ground_truth

errors: list[str] = []

yaml_files = sorted(GROUND_TRUTH_DIR.glob("*.yaml"))
if not yaml_files:
    print("ERROR: no YAML files found in data/ground_truth/", file=sys.stderr)
    sys.exit(1)

for path in yaml_files:
    try:
        data = load_ground_truth(path)
    except yaml.YAMLError as e:
        errors.append(f"{path.name}: YAML parse error: {e}")
        continue

    todo_fields = [k for k, v in data.items() if v == "TODO"]
    if todo_fields:
        errors.append(f"{path.name}: TODO in fields: {', '.join(todo_fields)}")
        continue

    try:
        Acord25(**data)
    except ValidationError as e:
        errors.append(f"{path.name}: validation error: {e}")

if errors:
    for msg in errors:
        print(f"FAIL  {msg}", file=sys.stderr)
    sys.exit(1)

print(f"OK  all {len(yaml_files)} label files are complete and valid.")

import datetime
from pathlib import Path
from typing import Any, Optional

import yaml
from pydantic import BaseModel


def load_ground_truth(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(Path(path).read_text())
    # PyYAML parses bare YYYY-MM-DD values as datetime.date; convert to ISO strings
    # so they pass Acord25's str fields without requiring quotes in the YAML files.
    return {k: v.isoformat() if isinstance(v, datetime.date) else v for k, v in data.items()}


class Acord25(BaseModel):
    insured_name: Optional[str] = None
    producer_name: Optional[str] = None
    certificate_date: Optional[str] = None  # ISO date string
    insurer_a_name: Optional[str] = None
    insurer_a_naic: Optional[str] = None
    gl_policy_number: Optional[str] = None
    gl_effective: Optional[str] = None      # ISO date string
    gl_expiry: Optional[str] = None         # ISO date string
    gl_each_occurrence: Optional[int] = None
    gl_general_aggregate: Optional[int] = None
    auto_policy_number: Optional[str] = None
    auto_combined_single_limit: Optional[int] = None
    umbrella_policy_number: Optional[str] = None
    umbrella_each_occurrence: Optional[int] = None
    wc_policy_number: Optional[str] = None
    wc_each_accident: Optional[int] = None
    certificate_holder: Optional[str] = None
    additional_insured_checked: Optional[bool] = None

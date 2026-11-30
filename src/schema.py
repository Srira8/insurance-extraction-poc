from typing import Optional
from pydantic import BaseModel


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

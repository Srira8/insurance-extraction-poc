from __future__ import annotations

import datetime
import re

from src.schema import Acord25

_DATE_FIELDS = ("certificate_date", "gl_effective", "gl_expiry")
_MONEY_FIELDS = (
    "gl_each_occurrence",
    "gl_general_aggregate",
    "auto_combined_single_limit",
    "umbrella_each_occurrence",
    "wc_each_accident",
)
# (effective_field, expiry_field, policy_number_field)
_COVERAGE_TRIPLES = [
    ("gl_effective", "gl_expiry", "gl_policy_number"),
]
# Non-GL policy number fields; compared against gl_policy_number for duplication check.
_OTHER_POLICY_FIELDS = ["auto_policy_number", "umbrella_policy_number", "wc_policy_number"]

# Matches a placeholder mask in an evidence quote:
#   \d[*]{1,}  – digit(s) immediately followed by one or more '*'  (e.g. "20**", "1*")
#   [*]{2,}    – two or more consecutive '*'                        (e.g. "**", "****")
#   [#]{2,}    – two or more consecutive '#'                        (e.g. "##", "####")
#   [Xx]{3,}   – three or more consecutive X/x                     (e.g. "XXX", "xxxxx")
# A lone '#' (column header "NAIC #") or lone '*' does NOT match.
_PLACEHOLDER_RE = re.compile(r"\d[*]+|[*]{2,}|[#]{2,}|[Xx]{3,}")


def validate(
    extraction: Acord25,
    evidence: dict[str, str] | None = None,
) -> list[str]:
    """Return a list of flag strings; empty list means no issues detected."""
    flags: list[str] = []
    data = extraction.model_dump()
    ev = evidence or {}

    # --- parse dates and collect as date objects for further checks ---
    parsed: dict[str, datetime.date | None] = {}
    for field in _DATE_FIELDS:
        val = data.get(field)
        if val is None:
            parsed[field] = None
            continue
        try:
            parsed[field] = datetime.date.fromisoformat(val)
        except (ValueError, TypeError):
            flags.append(f"{field}: not a valid ISO date ({val!r})")
            parsed[field] = None

    # --- expiry must be after effective ---
    for eff_f, exp_f, _ in _COVERAGE_TRIPLES:
        eff, exp = parsed.get(eff_f), parsed.get(exp_f)
        if eff is not None and exp is not None and exp <= eff:
            flags.append(
                f"{exp_f} ({data[exp_f]}) is not after {eff_f} ({data[eff_f]})"
            )

    # --- money must be non-negative ---
    for field in _MONEY_FIELDS:
        val = data.get(field)
        if val is not None and val < 0:
            flags.append(f"{field}: must be non-negative (got {val})")

    # --- NAIC must be exactly 5 digits ---
    naic = data.get("insurer_a_naic")
    if naic is not None and not re.fullmatch(r"\d{5}", str(naic)):
        flags.append(f"insurer_a_naic: expected 5 digits (got {naic!r})")

    # --- policy number required when its coverage dates are present ---
    for eff_f, exp_f, pol_f in _COVERAGE_TRIPLES:
        if (data.get(eff_f) is not None or data.get(exp_f) is not None) and data.get(pol_f) is None:
            flags.append(f"{pol_f}: missing but coverage dates are present")

    # --- same policy number copied across coverage lines ---
    gl_pol = data.get("gl_policy_number")
    if gl_pol is not None:
        for pol_f in _OTHER_POLICY_FIELDS:
            if data.get(pol_f) == gl_pol:
                flags.append(f"{pol_f}: same policy number on different coverage lines")

    # --- ungrounded value: evidence contains placeholder chars but extracted value does not ---
    for field, val in data.items():
        if val is None:
            continue
        quote = ev.get(field, "")
        if quote and _PLACEHOLDER_RE.search(quote) and not _PLACEHOLDER_RE.search(str(val)):
            flags.append(f"{field}: ungrounded value (evidence contains placeholder text)")

    return flags

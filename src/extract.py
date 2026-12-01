from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import fitz  # pymupdf
import pdfplumber
from anthropic import Anthropic
from pypdf import PdfReader

from src.schema import Acord25

_TEXT_MIN_CHARS = 100

_TOOL: dict[str, Any] = {
    "name": "extract_acord25",
    "description": "Extract structured fields from an ACORD 25 Certificate of Liability Insurance form.",
    "input_schema": {
        "type": "object",
        "properties": {
            "insured_name":              {"type": ["string", "null"]},
            "producer_name":             {"type": ["string", "null"]},
            "certificate_date":          {"type": ["string", "null"], "description": "ISO date YYYY-MM-DD"},
            "insurer_a_name":            {"type": ["string", "null"]},
            "insurer_a_naic":            {"type": ["string", "null"]},
            "gl_policy_number":          {"type": ["string", "null"]},
            "gl_effective":              {"type": ["string", "null"], "description": "ISO date YYYY-MM-DD"},
            "gl_expiry":                 {"type": ["string", "null"], "description": "ISO date YYYY-MM-DD"},
            "gl_each_occurrence":        {"type": ["integer", "null"]},
            "gl_general_aggregate":      {"type": ["integer", "null"]},
            "auto_policy_number":        {"type": ["string", "null"]},
            "auto_combined_single_limit":{"type": ["integer", "null"]},
            "umbrella_policy_number":    {"type": ["string", "null"]},
            "umbrella_each_occurrence":  {"type": ["integer", "null"]},
            "wc_policy_number":          {"type": ["string", "null"]},
            "wc_each_accident":          {"type": ["integer", "null"]},
            "certificate_holder":        {"type": ["string", "null"]},
            "additional_insured_checked":{"type": ["boolean", "null"]},
            "evidence": {
                "type": "object",
                "description": (
                    "Short verbatim quote from the form for each non-null field. "
                    "Keys match the field names above."
                ),
                "additionalProperties": {"type": "string"},
            },
        },
        "required": [],
    },
}

_SYSTEM = """\
You extract fields from ACORD 25 Certificate of Liability Insurance forms.

Rules — follow exactly:
1. Return null for every field that is blank or absent on the form. Never guess or infer.
2. Never promote placeholder text ("SAMPLE", "SPECIMEN", "XXXXX", "N/A", "00000", etc.) to a real value — return null.
3. For every non-null field, include a short verbatim evidence quote in the evidence object.
4. If the input spans multiple pages, extract only from the ACORD 25 certificate page itself.
5. Dates → ISO string YYYY-MM-DD.
6. Money → integer (strip $ and commas: "$1,000,000" → 1000000).
7. additional_insured_checked → true if the checkbox is checked, false if present but unchecked, null if not visible.
8. certificate_holder is the only field that includes a full address block. When AcroForm sub-fields split it (FullName, MailingAddress_LineOne, MailingAddress_LineTwo, CityName), concatenate them in order into a single newline-separated string. Every other field contains only its named value: insured_name and producer_name are the entity name only — no address lines.\
"""


def _find_acord25_page(path: Path) -> int:
    """Return the 0-based index of the page most likely to be the ACORD 25 certificate."""
    with pdfplumber.open(path) as pdf:
        for i, page in enumerate(pdf.pages):
            text = (page.extract_text() or "").upper()
            if "ACORD 25" in text or "CERTIFICATE OF LIABILITY" in text:
                return i
    return 0


def _extract_text(path: Path, page_index: int) -> tuple[str, bool]:
    with pdfplumber.open(path) as pdf:
        text = (pdf.pages[page_index].extract_text() or "").strip()
    return text, len(text) >= _TEXT_MIN_CHARS


def _extract_acroform(path: Path) -> tuple[dict[str, Any], bool]:
    raw = PdfReader(path).get_fields() or {}
    # pypdf returns Field objects; skip blanks so we don't pad the prompt with empty slots.
    fields = {name: field.value for name, field in raw.items() if field.value not in (None, "")}
    return fields, bool(fields)


def _render_page_png(path: Path, page_index: int, dpi: int = 150) -> bytes:
    doc = fitz.open(path)
    return doc.load_page(page_index).get_pixmap(dpi=dpi).tobytes("png")


def _build_messages(
    text: str,
    acroform_text: str,
    image_png: bytes,
    mode: str,
) -> list[dict[str, Any]]:
    content: list[dict[str, Any]] = []

    if mode in ("text", "both"):
        parts: list[str] = []
        if text:
            parts.append(f"=== TEXT LAYER ===\n{text}")
        if acroform_text:
            parts.append(f"=== ACROFORM FIELDS ===\n{acroform_text}")
        if parts:
            content.append({"type": "text", "text": "\n\n".join(parts)})

    if mode in ("vision", "both"):
        content.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/png",
                "data": base64.standard_b64encode(image_png).decode(),
            },
        })

    content.append({"type": "text", "text": "Extract all fields from this ACORD 25 form."})
    return [{"role": "user", "content": content}]


def run_extraction(
    pdf_path: Path | str,
    *,
    model: str = "claude-sonnet-4-6",
    mode: str = "both",
) -> dict[str, Any]:
    """
    Extract one PDF → call Claude → return a result dict ready for JSON output.

    Result keys: form, model, mode, sources_used, extraction, evidence,
                 flags (populated by caller), token_usage, raw_response.
    """
    path = Path(pdf_path)

    page_index = _find_acord25_page(path)
    text, has_text = _extract_text(path, page_index)
    acroform_fields, has_acroform = _extract_acroform(path)
    image_png = _render_page_png(path, page_index)

    sources_used: list[str] = []
    if mode in ("text", "both") and has_text:
        sources_used.append("text")
    if mode in ("text", "both") and has_acroform:
        sources_used.append("form_fields")
    if mode in ("vision", "both"):
        sources_used.append("image")

    acroform_text = "\n".join(f"{k}: {v}" for k, v in acroform_fields.items())

    # temperature=0 is not exposed by this SDK version; determinism comes from the frozen prompt.
    response = Anthropic().messages.create(
        model=model,
        max_tokens=4096,
        system=_SYSTEM,
        tools=[_TOOL],
        tool_choice={"type": "tool", "name": "extract_acord25"},
        messages=_build_messages(text, acroform_text, image_png, mode),
    )

    tool_input: dict[str, Any] = next(b for b in response.content if b.type == "tool_use").input
    raw_response = json.dumps(tool_input)
    evidence = tool_input.get("evidence") or {}
    extraction = Acord25(**{k: v for k, v in tool_input.items() if k in Acord25.model_fields})

    return {
        "form": path.stem,
        "model": model,
        "mode": mode,
        "sources_used": sources_used,
        "extraction": extraction.model_dump(),
        "evidence": evidence,
        "flags": [],  # populated by caller after validate()
        "token_usage": {
            "input_tokens": response.usage.input_tokens,
            "output_tokens": response.usage.output_tokens,
        },
        "raw_response": raw_response,
    }

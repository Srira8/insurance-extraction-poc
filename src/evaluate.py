#!/usr/bin/env python3
"""
Evaluate extraction outputs against ground-truth YAML labels.

Sections:
  run1 / run2  – per-run metrics for historical context
  final        – aggregate over final_a / final_b / final_c (mean, min, max,
                  per-form mean, hallucination rate, unstable fields,
                  systematic errors)
"""
from __future__ import annotations

import datetime
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import fitz  # pymupdf
import pdfplumber
from rapidfuzz import fuzz

from src.schema import Acord25, load_ground_truth
from src.validate import validate

ROOT = Path(__file__).parent.parent
GT_DIR = ROOT / "data" / "ground_truth"
FORMS_DIR = ROOT / "data" / "forms"
DOCS_DIR = ROOT / "docs"
FAILURES_DIR = DOCS_DIR / "failures"

RUN1_DIR = ROOT / "outputs" / "run1"
RUN2_DIR = ROOT / "outputs" / "run2"
FINAL_DIRS: dict[str, Path] = {
    "final_a": ROOT / "outputs" / "final_a",
    "final_b": ROOT / "outputs" / "final_b",
    "final_c": ROOT / "outputs" / "final_c",
}

BLANK_FORMS = frozenset({"05_seattle", "07_nps"})
PLACEHOLDER_RE = re.compile(r"\*|#|XXX|Specific\s+Dates", re.IGNORECASE)

DATE_FIELDS = frozenset({"certificate_date", "gl_effective", "gl_expiry"})
MONEY_FIELDS = frozenset({
    "gl_each_occurrence", "gl_general_aggregate",
    "auto_combined_single_limit", "umbrella_each_occurrence",
    "wc_each_accident",
})
FUZZY_FIELDS = frozenset({
    "insured_name", "producer_name", "insurer_a_name", "certificate_holder",
})
FUZZY_THRESHOLD = 90
ALL_FIELDS = list(Acord25.model_fields)

# Field corrected between run1 and run2 — documented as "found in run1, fixed by prompt rule".
DOCUMENTED_FIX = {
    "form": "02_mdot",
    "field": "certificate_holder",
    "fix_description": (
        "Prompt rule 8 (scoped to certificate_holder): concatenate AcroForm address "
        "sub-fields (FullName + LineOne + LineTwo + CityName) into a single string."
    ),
}

# Labels whose ground-truth value is interpretive / ambiguous.
AMBIGUOUS_LABELS: dict[tuple[str, str], str] = {
    ("08_syracuse", "additional_insured_checked"): (
        "Blank template form: the ADDL INSD checkbox has no filled state. "
        "GT 'false' is an editorial interpretation, not read from a completed form. "
        "The description field mentions additional-insured language, so both true and false "
        "are defensible — treat evaluation of this field as advisory only."
    ),
}


# ── normalisation ──────────────────────────────────────────────────────────────

def _norm_date(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    try:
        return datetime.date.fromisoformat(s).isoformat()
    except ValueError:
        pass
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{2,4})$", s)
    if m:
        mo, dy, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if yr < 100:
            yr += 2000
        try:
            return datetime.date(yr, mo, dy).isoformat()
        except ValueError:
            pass
    return None


def _norm_money(val: Any) -> int | None:
    if val is None:
        return None
    if isinstance(val, int):
        return val
    cleaned = re.sub(r"[$,\s]", "", str(val))
    try:
        return int(cleaned)
    except ValueError:
        return None


def _norm_name(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", str(val).upper())).strip()


def _is_placeholder(val: Any) -> bool:
    return val is not None and bool(PLACEHOLDER_RE.search(str(val)))


def _fields_match(gt: Any, pred: Any, field_name: str) -> bool:
    if gt is None and pred is None:
        return True
    if gt is None or pred is None:
        return False
    if field_name in DATE_FIELDS:
        return _norm_date(gt) == _norm_date(pred)
    if field_name in MONEY_FIELDS:
        return _norm_money(gt) == _norm_money(pred)
    if field_name == "additional_insured_checked":
        return bool(gt) == bool(pred)
    if field_name in FUZZY_FIELDS:
        return fuzz.ratio(_norm_name(gt), _norm_name(pred)) >= FUZZY_THRESHOLD
    return str(gt).strip() == str(pred).strip()


# ── data classes ───────────────────────────────────────────────────────────────

@dataclass
class FieldResult:
    field: str
    gt: Any
    pred: Any
    strict_match: bool
    lenient_match: bool
    is_hallucination: bool
    is_placeholder_gt: bool
    evidence: str


@dataclass
class FormResult:
    form: str
    is_blank: bool
    sources_used: list[str]
    fields: list[FieldResult]
    flags: list[str]


# ── loading ────────────────────────────────────────────────────────────────────

def evaluate_form(stem: str, run_dir: Path | None = None) -> FormResult:
    run_dir = run_dir or (ROOT / "outputs")
    out = json.loads((run_dir / f"{stem}.json").read_text())
    gt_raw = load_ground_truth(GT_DIR / f"{stem}.yaml")
    evidence_map: dict[str, str] = out.get("evidence") or {}

    field_results: list[FieldResult] = []
    for f in ALL_FIELDS:
        gt_val = gt_raw.get(f)
        pred_val = out["extraction"].get(f)
        is_ph = _is_placeholder(gt_val)
        strict = _fields_match(gt_val, pred_val, f)
        lenient = True if (is_ph and pred_val is None) else strict
        field_results.append(FieldResult(
            field=f, gt=gt_val, pred=pred_val,
            strict_match=strict, lenient_match=lenient,
            is_hallucination=(gt_val is None and pred_val is not None),
            is_placeholder_gt=is_ph,
            evidence=evidence_map.get(f, ""),
        ))

    extraction = Acord25(**{k: v for k, v in out["extraction"].items() if k in Acord25.model_fields})
    live_flags = validate(extraction, evidence_map)
    return FormResult(
        form=stem, is_blank=(stem in BLANK_FORMS),
        sources_used=out.get("sources_used", []),
        fields=field_results, flags=live_flags,
    )


def evaluate_run(run_dir: Path) -> list[FormResult]:
    return [evaluate_form(p.stem, run_dir) for p in sorted(run_dir.glob("*.json"))]


# ── single-run metrics ─────────────────────────────────────────────────────────

def compute_metrics(forms: list[FormResult]) -> dict[str, Any]:
    filled = [f for f in forms if not f.is_blank]

    s_ok = s_tot = l_ok = l_tot = 0
    per_field_s: dict[str, list[bool]] = {f: [] for f in ALL_FIELDS}
    per_field_l: dict[str, list[bool]] = {f: [] for f in ALL_FIELDS}
    per_form_s: dict[str, float] = {}
    per_form_l: dict[str, float] = {}
    per_form_src: dict[str, list[str]] = {}

    for form in filled:
        n = len(form.fields)
        fs = fl = 0
        for fr in form.fields:
            s_tot += 1; l_tot += 1
            if fr.strict_match:  s_ok += 1; fs += 1
            if fr.lenient_match: l_ok += 1; fl += 1
            per_field_s[fr.field].append(fr.strict_match)
            per_field_l[fr.field].append(fr.lenient_match)
        per_form_s[form.form] = fs / n
        per_form_l[form.form] = fl / n
        per_form_src[form.form] = form.sources_used

    hall_tot = hall_n = 0
    for form in forms:
        for fr in form.fields:
            if fr.gt is None:
                hall_tot += 1
                if fr.is_hallucination: hall_n += 1

    flag_tp = flag_fp = flag_fn = 0
    flag_fp_list: list[dict[str, str]] = []
    for form in filled:
        for fr in form.fields:
            flagged = any(fl.startswith(fr.field) for fl in form.flags)
            if not fr.strict_match:
                if flagged: flag_tp += 1
                else:       flag_fn += 1
            else:
                if flagged:
                    flag_fp += 1
                    flag_fp_list.append({"form": form.form, "field": fr.field,
                                         "flag": next(fl for fl in form.flags if fl.startswith(fr.field))})

    return {
        "strict_accuracy":  s_ok  / s_tot  if s_tot  else 0.0,
        "lenient_accuracy": l_ok  / l_tot  if l_tot  else 0.0,
        "per_field_strict":  {f: (sum(v)/len(v) if v else None) for f,v in per_field_s.items()},
        "per_field_lenient": {f: (sum(v)/len(v) if v else None) for f,v in per_field_l.items()},
        "per_form_strict":  per_form_s,
        "per_form_lenient": per_form_l,
        "per_form_sources": per_form_src,
        "hallucination_null_slots": hall_tot,
        "hallucination_count": hall_n,
        "hallucination_rate": hall_n / hall_tot if hall_tot else 0.0,
        "validator_true_positives": flag_tp,
        "validator_false_positives": flag_fp,
        "validator_false_negatives": flag_fn,
        "validator_fp_list": flag_fp_list,
    }


# ── run-pair comparison ────────────────────────────────────────────────────────

def compare_runs(
    run1_forms: list[FormResult],
    run2_forms: list[FormResult],
) -> list[dict[str, Any]]:
    r1 = {f.form: {fr.field: fr for fr in f.fields} for f in run1_forms}
    r2 = {f.form: {fr.field: fr for fr in f.fields} for f in run2_forms}
    changes: list[dict[str, Any]] = []
    for stem in sorted(set(r1) & set(r2)):
        for field in ALL_FIELDS:
            fr1 = r1[stem].get(field)
            fr2 = r2[stem].get(field)
            if fr1 is None or fr2 is None:
                continue
            sc = fr1.strict_match != fr2.strict_match
            lc = fr1.lenient_match != fr2.lenient_match
            if sc or lc:
                direction = (
                    "fixed"            if sc and fr2.strict_match  else
                    "regressed"        if sc and not fr2.strict_match else
                    "lenient-improved" if lc and fr2.lenient_match  else
                    "lenient-regressed"
                )
                changes.append({
                    "form": stem, "field": field, "direction": direction,
                    "strict_run1":  fr1.strict_match,  "strict_run2":  fr2.strict_match,
                    "lenient_run1": fr1.lenient_match, "lenient_run2": fr2.lenient_match,
                    "run1_extracted": str(fr1.pred) if fr1.pred is not None else "null",
                    "run2_extracted": str(fr2.pred) if fr2.pred is not None else "null",
                })
    return changes


# ── final aggregate (3 runs) ───────────────────────────────────────────────────

def compute_final_metrics(all_runs: dict[str, list[FormResult]]) -> dict[str, Any]:
    per_run = {label: compute_metrics(forms) for label, forms in all_runs.items()}
    n = len(all_runs)

    strict_vals  = [m["strict_accuracy"]  for m in per_run.values()]
    lenient_vals = [m["lenient_accuracy"] for m in per_run.values()]

    filled_stems = sorted({
        f.form for forms in all_runs.values() for f in forms if not f.is_blank
    })

    per_form_strict_mean:  dict[str, float] = {}
    per_form_lenient_mean: dict[str, float] = {}
    for stem in filled_stems:
        sv = [m["per_form_strict"].get(stem, 0.0)  for m in per_run.values()]
        lv = [m["per_form_lenient"].get(stem, 0.0) for m in per_run.values()]
        per_form_strict_mean[stem]  = sum(sv) / n
        per_form_lenient_mean[stem] = sum(lv) / n

    # Hallucination: total across all runs
    hall_n   = sum(1 for forms in all_runs.values() for f in forms
                   for fr in f.fields if fr.is_hallucination)
    hall_tot = sum(1 for forms in all_runs.values() for f in forms
                   for fr in f.fields if fr.gt is None)

    # Unstable fields: strict or lenient result differs across runs
    unstable: list[dict[str, Any]] = []
    for stem in filled_stems:
        for field in ALL_FIELDS:
            run_res: dict[str, tuple[bool, bool]] = {}
            for label, forms in all_runs.items():
                frm = next((f for f in forms if f.form == stem), None)
                if frm:
                    fr = next((r for r in frm.fields if r.field == field), None)
                    if fr:
                        run_res[label] = (fr.strict_match, fr.lenient_match)
            if len({v[0] for v in run_res.values()}) > 1 or \
               len({v[1] for v in run_res.values()}) > 1:
                unstable.append({
                    "form": stem, "field": field,
                    "per_run_strict":  {l: v[0] for l, v in run_res.items()},
                    "per_run_lenient": {l: v[1] for l, v in run_res.items()},
                })

    # Systematic errors: lenient_match = False in every run (non-blank only)
    systematic: list[dict[str, Any]] = []
    for stem in filled_stems:
        for field in ALL_FIELDS:
            details: dict[str, FieldResult] = {}
            for label, forms in all_runs.items():
                frm = next((f for f in forms if f.form == stem), None)
                if frm:
                    fr = next((r for r in frm.fields if r.field == field), None)
                    if fr:
                        details[label] = fr
            if details and not any(fr.lenient_match for fr in details.values()):
                rep = next(iter(details.values()))  # representative (first run)
                systematic.append({
                    "form": stem, "field": field,
                    "gt": rep.gt,
                    "is_placeholder_gt": rep.is_placeholder_gt,
                    "pred_per_run":     {l: fr.pred     for l, fr in details.items()},
                    "evidence_per_run": {l: fr.evidence for l, fr in details.items()},
                })

    return {
        "per_run": per_run,
        "strict_mean": sum(strict_vals)  / n,
        "strict_min":  min(strict_vals),
        "strict_max":  max(strict_vals),
        "lenient_mean": sum(lenient_vals) / n,
        "lenient_min":  min(lenient_vals),
        "lenient_max":  max(lenient_vals),
        "per_form_strict_mean":  per_form_strict_mean,
        "per_form_lenient_mean": per_form_lenient_mean,
        "hallucination_rate":  hall_n / hall_tot if hall_tot else 0.0,
        "hallucination_count": hall_n,
        "hallucination_null_slots": hall_tot,
        "unstable_fields":   unstable,
        "systematic_errors": systematic,
    }


# ── root-cause for systematic errors ──────────────────────────────────────────

def _systematic_root_cause(error: dict[str, Any], all_runs: dict[str, list[FormResult]]) -> str:
    field = error["field"]
    gt    = error["gt"]
    preds = list(error["pred_per_run"].values())

    if field == "additional_insured_checked":
        return "checkbox"
    # GT is a placeholder AND model returns a non-null value → "placeholder"
    if _is_placeholder(gt) and any(p is not None for p in preds):
        return "placeholder"
    # AcroForm source, model returns something, GT has a value → "form-field"
    first_forms = next(iter(all_runs.values()))
    frm = next((f for f in first_forms if f.form == error["form"]), None)
    if frm and "form_fields" in frm.sources_used:
        if all(p is not None for p in preds) and gt is not None:
            return "form-field"
    # Model returns null for a filled (non-placeholder) field → "layout"
    if all(p is None for p in preds) and gt is not None:
        return "layout"
    return "layout"


def pick_systematic_failures(
    all_runs: dict[str, list[FormResult]],
    systematic_errors: list[dict[str, Any]],
    n: int = 3,
) -> list[dict[str, Any]]:
    if not systematic_errors:
        return []

    # Sort by per-form lenient mean (worst form first), then by field name
    first_metrics = compute_metrics(next(iter(all_runs.values())))
    errors = sorted(
        systematic_errors,
        key=lambda e: (first_metrics["per_form_lenient"].get(e["form"], 1.0), e["field"]),
    )

    seen_causes: set[str] = set()
    selected: list[dict[str, Any]] = []

    def _build(error: dict) -> dict[str, Any]:
        cause   = _systematic_root_cause(error, all_runs)
        ambig   = AMBIGUOUS_LABELS.get((error["form"], error["field"]))
        rep_pred = next(iter(error["pred_per_run"].values()))
        rep_ev   = next(iter(error["evidence_per_run"].values()))
        return {
            "form": error["form"], "field": error["field"],
            "expected":  str(error["gt"]) if error["gt"] is not None else "null",
            "extracted": str(rep_pred) if rep_pred is not None else "null",
            "evidence":  rep_ev or "(none)",
            "root_cause": cause,
            "label_ambiguous": bool(ambig),
            "ambiguous_note":  ambig or "",
            "pred_per_run": {l: (str(p) if p is not None else "null")
                             for l, p in error["pred_per_run"].items()},
        }

    # First pass: distinct root causes
    for error in errors:
        if len(selected) >= n:
            break
        cause = _systematic_root_cause(error, all_runs)
        if cause not in seen_causes:
            seen_causes.add(cause)
            selected.append(_build(error))

    # Second pass: fill remaining (allow repeated causes, skip already-selected)
    if len(selected) < n:
        done = {(s["form"], s["field"]) for s in selected}
        for error in errors:
            if len(selected) >= n:
                break
            key = (error["form"], error["field"])
            if key not in done:
                done.add(key)
                selected.append(_build(error))

    return selected[:n]


# ── backward-compat failure picker (run1 / run2) ──────────────────────────────

def pick_failure_cases(forms: list[FormResult], n: int = 3) -> list[dict[str, Any]]:
    filled = [f for f in forms if not f.is_blank]
    cands: list[tuple[float, int, FormResult, FieldResult]] = []
    for form in filled:
        acc = sum(fr.strict_match for fr in form.fields) / len(form.fields)
        for fr in form.fields:
            if not fr.strict_match:
                cands.append((acc, int(fr.lenient_match), form, fr))
    cands.sort(key=lambda x: (x[0], x[1]))

    def _rc(fr: FieldResult, form: FormResult) -> str:
        if fr.field == "additional_insured_checked": return "checkbox"
        if (fr.field in FUZZY_FIELDS and fr.pred is not None and fr.gt is not None
                and "\n" in str(fr.pred) and "\n" not in str(fr.gt)):
            return "prompt"
        if fr.is_placeholder_gt and fr.pred is not None: return "placeholder"
        if "form_fields" in form.sources_used and fr.pred is not None and fr.gt is not None:
            return "form-field"
        return "layout"

    seen: set[str] = set()
    selected: list[dict[str, Any]] = []

    def _add(form: FormResult, fr: FieldResult) -> None:
        cause = _rc(fr, form)
        selected.append({
            "form": form.form, "field": fr.field,
            "expected":  str(fr.gt) if fr.gt is not None else "null",
            "extracted": str(fr.pred) if fr.pred is not None else "null",
            "evidence": fr.evidence or "(none)",
            "root_cause": cause,
            "strict_match": fr.strict_match, "lenient_match": fr.lenient_match,
        })

    for acc, li, form, fr in cands:
        if len(selected) >= n: break
        cause = _rc(fr, form)
        if cause not in seen:
            seen.add(cause)
            _add(form, fr)

    if len(selected) < n:
        done = {(s["form"], s["field"]) for s in selected}
        for acc, li, form, fr in cands:
            if len(selected) >= n: break
            if (form.form, fr.field) not in done:
                done.add((form.form, fr.field))
                _add(form, fr)

    return selected[:n]


# ── page crop ──────────────────────────────────────────────────────────────────

def _find_acord25_page(pdf_path: Path) -> int:
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages):
            if "CERTIFICATE OF LIABILITY" in (page.extract_text() or "").upper():
                return i
    return 0


def save_failure_crop(
    form_stem: str,
    field_name: str,
    run_dir: Path,
    suffix: str = "",
) -> Path:
    FAILURES_DIR.mkdir(parents=True, exist_ok=True)
    out_path = FAILURES_DIR / f"{form_stem}_{field_name}{suffix}.png"

    run_output = json.loads((run_dir / f"{form_stem}.json").read_text())
    evidence  = (run_output.get("evidence") or {}).get(field_name, "")
    extracted = run_output["extraction"].get(field_name)

    pdf_path  = FORMS_DIR / f"{form_stem}.pdf"
    page_idx  = _find_acord25_page(pdf_path)
    doc       = fitz.open(pdf_path)
    page      = doc.load_page(page_idx)

    search_term = (evidence if extracted is not None else "").split("\n")[0][:60].strip()
    if search_term not in ("(none)", "null", ""):
        for rect in page.search_for(search_term):
            expanded = fitz.Rect(rect.x0 - 2, rect.y0 - 2, rect.x1 + 2, rect.y1 + 2)
            page.draw_rect(expanded, color=(1, 0, 0), width=2)

    page.get_pixmap(dpi=120).save(str(out_path))
    return out_path


# ── markdown ───────────────────────────────────────────────────────────────────

def _pct(v: float | None) -> str:
    return f"{v * 100:.1f}%" if v is not None else "—"


def _delta(v1: float | None, v2: float | None) -> str:
    if v1 is None or v2 is None:
        return "—"
    d = (v2 - v1) * 100
    return f"{'+' if d >= 0 else ''}{d:.1f}pp"


def build_markdown(
    run1_metrics: dict[str, Any],
    run2_metrics: dict[str, Any],
    r1r2_changes: list[dict[str, Any]],
    final_metrics: dict[str, Any],
    failure_cases: list[dict[str, Any]],
    documented_fix: dict[str, Any],
    today: str,
    all_runs: dict[str, list[FormResult]] | None = None,
) -> str:
    lines = [
        "# ACORD 25 Extraction Evaluation",
        "",
        f"Generated: {today}",
        "",
        "---",
        "",
        "## Final Evaluation (3 runs: final\\_a, final\\_b, final\\_c)",
        "",
        "> Lenient accuracy counts a placeholder GT + null prediction as **correct**.",
        "> Strict accuracy counts it as wrong.",
        "",
        "### Aggregate Accuracy",
        "",
        "| Metric | Mean | Min | Max |",
        "|--------|------|-----|-----|",
        f"| Strict accuracy  | {_pct(final_metrics['strict_mean'])} | {_pct(final_metrics['strict_min'])} | {_pct(final_metrics['strict_max'])} |",
        f"| Lenient accuracy | {_pct(final_metrics['lenient_mean'])} | {_pct(final_metrics['lenient_min'])} | {_pct(final_metrics['lenient_max'])} |",
        f"| Hallucination rate ({final_metrics['hallucination_null_slots']} null slots, 3 runs) | {_pct(final_metrics['hallucination_rate'])} | — | — |",
        "",
        "### Per-Form Mean Accuracy",
        "",
        "| Form | Strict mean | Lenient mean |",
        "|------|-------------|--------------|",
    ]
    for form in sorted(final_metrics["per_form_strict_mean"]):
        s = final_metrics["per_form_strict_mean"][form]
        l = final_metrics["per_form_lenient_mean"][form]
        lines.append(f"| {form} | {_pct(s)} | {_pct(l)} |")

    # Unstable fields
    unstable = final_metrics["unstable_fields"]
    lines += [
        "",
        f"### Unstable Fields  ({len(unstable)} across 3 runs)",
        "",
    ]
    if unstable:
        lines += ["| Form | Field | final\\_a strict | final\\_b strict | final\\_c strict |",
                  "|------|-------|-----------------|-----------------|-----------------|"]
        for u in unstable:
            vals = " | ".join(str(u["per_run_strict"].get(k, "?")) for k in FINAL_DIRS)
            lines.append(f"| {u['form']} | {u['field']} | {vals} |")
    else:
        lines.append("*No unstable fields — all 3 runs agreed on every form+field.*")

    # Systematic errors (lenient fail in all 3 runs)
    systematic = final_metrics["systematic_errors"]
    lines += [
        "",
        f"### Systematic Errors  ({len(systematic)} fields, lenient-fail in all 3 runs)",
        "",
    ]
    if systematic:
        lines += ["| Form | Field | GT | Extracted (run a) | Root cause |",
                  "|------|-------|----|-------------------|------------|"]
        for se in systematic:
            gt = str(se["gt"])[:30] if se["gt"] is not None else "null"
            pred = str(list(se["pred_per_run"].values())[0])[:30] if list(se["pred_per_run"].values())[0] is not None else "null"
            cause = _systematic_root_cause(se, all_runs or {})
            ambig = "⚠ ambiguous" if AMBIGUOUS_LABELS.get((se["form"], se["field"])) else ""
            lines.append(f"| {se['form']} | {se['field']} | `{gt}` | `{pred}` | {cause} {ambig} |")
    else:
        lines.append("*No systematic errors — every field passes lenient in at least one run.*")

    # Final failure cases
    lines += ["", "### Run 2 Failure Cases (systematic errors, lenient-fail in all 3 runs)", ""]
    if failure_cases:
        for i, fc in enumerate(failure_cases, 1):
            ambig_note = f"\n\n> ⚠ **Label ambiguous**: {fc['ambiguous_note']}" if fc.get("label_ambiguous") else ""
            lines += [
                f"#### {i}. `{fc['form']}` — `{fc['field']}`",
                "",
                "| | Value |",
                "|---|---|",
                f"| Expected | `{fc['expected']}` |",
                f"| Extracted | `{fc['extracted']}` |",
                f"| Evidence | {fc['evidence']} |",
                f"| Root cause | **{fc['root_cause']}** |",
                f"| Predictions | " + " · ".join(f"{l}: `{p}`" for l, p in fc.get("pred_per_run", {}).items()) + " |",
                ambig_note,
                "",
                f"![{fc['form']} {fc['field']}](failures/{fc['form']}_{fc['field']}_final.png)",
                "",
            ]
    else:
        lines.append("*No systematic lenient failures in the final runs.*")

    # Validator TP/FP/FN
    lines += [
        "",
        "---",
        "",
        "## Validator Performance",
        "",
        "| Run | TP | FP | FN |",
        "|-----|----|----|-----|",
        f"| run1 | {run1_metrics['validator_true_positives']} | {run1_metrics['validator_false_positives']} | {run1_metrics['validator_false_negatives']} |",
        f"| run2 | {run2_metrics['validator_true_positives']} | {run2_metrics['validator_false_positives']} | {run2_metrics['validator_false_negatives']} |",
    ]
    if all_runs:
        for label, run_forms in all_runs.items():
            m = compute_metrics(run_forms)
            lines.append(f"| {label} | {m['validator_true_positives']} | {m['validator_false_positives']} | {m['validator_false_negatives']} |")

    # collect unique FPs across all runs
    seen_fp: set[tuple[str, str]] = set()
    all_fp_items: list[dict[str, str]] = []
    for m in ([run1_metrics, run2_metrics] + ([compute_metrics(f) for f in (all_runs or {}).values()])):
        for fp_item in m.get("validator_fp_list", []):
            key = (fp_item["form"], fp_item["field"])
            if key not in seen_fp:
                seen_fp.add(key)
                all_fp_items.append(fp_item)

    if all_fp_items:
        lines += [
            "",
            "**False positives** (flag raised on a correctly extracted field):",
            "",
            "| Form | Field | Flag |",
            "|------|-------|------|",
        ]
        for fp_item in all_fp_items:
            lines.append(f"| {fp_item['form']} | {fp_item['field']} | `{fp_item['flag']}` |")
    else:
        lines += ["", "*No false positives.*"]

    # Documented fix
    lines += [
        "",
        "---",
        "",
        "## Documented Fix: `02_mdot` — `certificate_holder`  (found run 1 → fixed run 2)",
        "",
        f"**Fix:** {documented_fix['fix_description']}",
        "",
        "| | Run 1 | Run 2 |",
        "|---|---|---|",
        f"| Extracted | `{documented_fix['run1_extracted']}` | `{documented_fix['run2_extracted'][:70]}…` |",
        f"| Strict match | {documented_fix['strict_run1']} | {documented_fix['strict_run2']} |",
        "",
        "| Run 1 (before fix) | Run 2 (after fix) |",
        "|---|---|",
        "| ![run1 crop](failures/02_mdot_certificate_holder_run1.png) | ![run2 crop](failures/02_mdot_certificate_holder_run2.png) |",
        "",
        "---",
        "",
        "## Run 1 → Run 2 Changes (historical)",
        "",
    ]
    fixed    = [c for c in r1r2_changes if c["direction"] == "fixed"]
    regr     = [c for c in r1r2_changes if c["direction"] == "regressed"]
    improved = [c for c in r1r2_changes if "improved" in c["direction"]]
    lines.append(f"**{len(fixed)} fixed · {len(regr)} regressed · {len(improved)} lenient-improved**")
    if r1r2_changes:
        lines += [
            "",
            "| Form | Field | Direction | Run 1 | Run 2 |",
            "|------|-------|-----------|-------|-------|",
        ]
        for c in r1r2_changes:
            r1e = c["run1_extracted"].replace("\n", " / ")[:35]
            r2e = c["run2_extracted"].replace("\n", " / ")[:35]
            lines.append(f"| {c['form']} | {c['field']} | **{c['direction']}** | `{r1e}` | `{r2e}` |")

    return "\n".join(lines)


# ── main ───────────────────────────────────────────────────────────────────────

def main() -> None:
    for label, d in FINAL_DIRS.items():
        if not d.exists():
            raise SystemExit(f"Missing {d} — run scripts/run.py --output-dir outputs/{label}")

    # Historical runs
    run1_forms = evaluate_run(RUN1_DIR)
    run2_forms = evaluate_run(RUN2_DIR)
    run1_metrics = compute_metrics(run1_forms)
    run2_metrics = compute_metrics(run2_forms)
    r1r2_changes = compare_runs(run1_forms, run2_forms)

    # Final 3 runs
    all_final: dict[str, list[FormResult]] = {
        label: evaluate_run(d) for label, d in FINAL_DIRS.items()
    }
    final_metrics = compute_final_metrics(all_final)

    systematic_failures = pick_systematic_failures(all_final, final_metrics["systematic_errors"])

    FAILURES_DIR.mkdir(parents=True, exist_ok=True)

    # Crops for systematic failures
    for fc in systematic_failures:
        p = save_failure_crop(fc["form"], fc["field"], FINAL_DIRS["final_a"], suffix="_final")
        print(f"  crop → {p.relative_to(ROOT)}")

    # Documented fix before/after crops
    crop_r1 = save_failure_crop("02_mdot", "certificate_holder", RUN1_DIR, suffix="_run1")
    crop_r2 = save_failure_crop("02_mdot", "certificate_holder", RUN2_DIR, suffix="_run2")
    print(f"  fix run1 → {crop_r1.relative_to(ROOT)}")
    print(f"  fix run2 → {crop_r2.relative_to(ROOT)}")

    # Enrich documented_fix with per-run values
    fix_r1 = next(fr for f in run1_forms if f.form == "02_mdot"
                  for fr in f.fields if fr.field == "certificate_holder")
    fix_r2 = next(fr for f in run2_forms if f.form == "02_mdot"
                  for fr in f.fields if fr.field == "certificate_holder")
    documented_fix = {
        **DOCUMENTED_FIX,
        "run1_extracted": str(fix_r1.pred) if fix_r1.pred is not None else "null",
        "run2_extracted": str(fix_r2.pred) if fix_r2.pred is not None else "null",
        "strict_run1": fix_r1.strict_match,
        "strict_run2": fix_r2.strict_match,
        "crop_run1": str(crop_r1.relative_to(ROOT)),
        "crop_run2": str(crop_r2.relative_to(ROOT)),
    }

    today = datetime.date.today().isoformat()

    # results.json
    results = {
        "generated": today,
        "run1": {"dir": str(RUN1_DIR.relative_to(ROOT)), "metrics": run1_metrics},
        "run2": {
            "dir": str(RUN2_DIR.relative_to(ROOT)),
            "metrics": run2_metrics,
            "changes_from_run1": r1r2_changes,
        },
        "final": {
            "dirs": {l: str(d.relative_to(ROOT)) for l, d in FINAL_DIRS.items()},
            "per_run_metrics": {l: compute_metrics(f) for l, f in all_final.items()},
            "aggregate": {
                k: v for k, v in final_metrics.items()
                if k != "per_run"   # already in per_run_metrics
            },
            "systematic_failures": systematic_failures,
        },
        "documented_fixes": [documented_fix],
    }
    (ROOT / "results.json").write_text(json.dumps(results, indent=2, default=str))
    print("  saved → results.json")

    DOCS_DIR.mkdir(exist_ok=True)
    (DOCS_DIR / "evaluation.md").write_text(
        build_markdown(run1_metrics, run2_metrics, r1r2_changes,
                       final_metrics, systematic_failures, documented_fix, today,
                       all_runs=all_final)
    )
    print("  saved → docs/evaluation.md")

    # Console summary
    w = 72
    print()
    print("=" * w)
    print("FINAL EVALUATION  (mean / min / max over 3 runs)")
    print("-" * w)
    print(f"  Strict  accuracy : {_pct(final_metrics['strict_mean'])} "
          f"[{_pct(final_metrics['strict_min'])} – {_pct(final_metrics['strict_max'])}]")
    print(f"  Lenient accuracy : {_pct(final_metrics['lenient_mean'])} "
          f"[{_pct(final_metrics['lenient_min'])} – {_pct(final_metrics['lenient_max'])}]")
    print(f"  Hallucination    : {_pct(final_metrics['hallucination_rate'])} "
          f"({final_metrics['hallucination_count']}/{final_metrics['hallucination_null_slots']} null slots, 3 runs)")
    print(f"  Unstable fields  : {len(final_metrics['unstable_fields'])}")
    print(f"  Systematic errors: {len(final_metrics['systematic_errors'])}")
    print("=" * w)

    print()
    print(f"{'FORM':<20} {'STRICT MEAN':>12} {'LENIENT MEAN':>13}")
    print("-" * w)
    for form in sorted(final_metrics["per_form_strict_mean"]):
        s = final_metrics["per_form_strict_mean"][form]
        l = final_metrics["per_form_lenient_mean"][form]
        print(f"  {form:<18} {_pct(s):>12} {_pct(l):>13}")

    if final_metrics["unstable_fields"]:
        print()
        print("Unstable fields:")
        for u in final_metrics["unstable_fields"]:
            vals = {l: u["per_run_strict"].get(l) for l in FINAL_DIRS}
            print(f"  {u['form']:<18}  {u['field']:<30}  {vals}")

    if final_metrics["systematic_errors"]:
        print()
        print("Systematic errors (lenient-fail in all 3 runs):")
        for se in final_metrics["systematic_errors"]:
            ambig = " ⚠ AMBIGUOUS LABEL" if AMBIGUOUS_LABELS.get((se["form"], se["field"])) else ""
            cause = _systematic_root_cause(se, all_final)
            print(f"  {se['form']:<18}  {se['field']:<30}  cause={cause}{ambig}")

    if systematic_failures:
        print()
        print("Failure cases (systematic, lenient-fail):")
        for i, fc in enumerate(systematic_failures, 1):
            ambig = " ⚠ label ambiguous" if fc["label_ambiguous"] else ""
            print(f"  {i}. {fc['form']}  {fc['field']}  cause={fc['root_cause']}{ambig}")
            print(f"       expected:  {fc['expected'][:60]}")
            print(f"       extracted: {fc['extracted'][:60]}")

    print()
    print("Validator TP / FP / FN")
    print("-" * w)
    for label, m in [("run1", run1_metrics), ("run2", run2_metrics)]:
        tp = m["validator_true_positives"]
        fp = m["validator_false_positives"]
        fn = m["validator_false_negatives"]
        print(f"  {label:<10}  TP={tp}  FP={fp}  FN={fn}")
    for label, d in FINAL_DIRS.items():
        m = compute_metrics(all_final[label])
        tp = m["validator_true_positives"]
        fp = m["validator_false_positives"]
        fn = m["validator_false_negatives"]
        print(f"  {label:<10}  TP={tp}  FP={fp}  FN={fn}")
    print()
    print("False positives (flag on a correctly extracted field):")
    all_fp: list[dict[str, str]] = []
    for label, d in FINAL_DIRS.items():
        m = compute_metrics(all_final[label])
        for fp_item in m["validator_fp_list"]:
            if fp_item not in all_fp:
                all_fp.append(fp_item)
    for label, m in [("run1", run1_metrics), ("run2", run2_metrics)]:
        for fp_item in m["validator_fp_list"]:
            if fp_item not in all_fp:
                all_fp.append(fp_item)
    if all_fp:
        for fp_item in all_fp:
            print(f"  {fp_item['form']:<18}  {fp_item['field']:<30}  {fp_item['flag']}")
    else:
        print("  (none)")


if __name__ == "__main__":
    main()

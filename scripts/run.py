#!/usr/bin/env python3
"""Run ACORD 25 extraction on one or more PDFs and write outputs/<form>.json."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

if not os.environ.get("ANTHROPIC_API_KEY"):
    print(
        "ERROR: ANTHROPIC_API_KEY is not set.\n"
        "Add it to .env in the project root:  ANTHROPIC_API_KEY=sk-ant-...",
        file=sys.stderr,
    )
    sys.exit(1)

from src.extract import run_extraction
from src.schema import Acord25
from src.validate import validate


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Extract ACORD 25 fields from PDFs via Claude.")
    p.add_argument(
        "--mode",
        choices=["text", "vision", "both"],
        default="both",
        help="Which input sources to send to Claude (default: both)",
    )
    p.add_argument(
        "--model",
        default="claude-sonnet-4-6",
        help="Anthropic model ID (default: claude-sonnet-4-6)",
    )
    p.add_argument(
        "--output-dir",
        default=None,
        metavar="DIR",
        help="Directory to write output JSONs (default: outputs/)",
    )
    p.add_argument(
        "forms",
        nargs="*",
        metavar="PDF",
        help="PDF paths to process (default: all files in data/forms/)",
    )
    return p.parse_args()


def main() -> None:
    args = _parse_args()

    forms_dir = ROOT / "data" / "forms"
    outputs_dir = Path(args.output_dir) if args.output_dir else ROOT / "outputs"
    outputs_dir.mkdir(parents=True, exist_ok=True)

    pdf_paths = (
        [Path(f) for f in args.forms]
        if args.forms
        else sorted(forms_dir.glob("*.pdf"))
    )

    summary_rows: list[tuple] = []

    for pdf_path in pdf_paths:
        print(f"  {pdf_path.name} ...", end=" ", flush=True)
        try:
            result = run_extraction(pdf_path, model=args.model, mode=args.mode)
            flags = validate(Acord25(**result["extraction"]))
            result["flags"] = flags

            out_path = outputs_dir / f"{pdf_path.stem}.json"
            out_path.write_text(json.dumps(result, indent=2))

            null_count = sum(1 for v in result["extraction"].values() if v is None)
            tok = result["token_usage"]
            print(f"flags={len(flags)}  nulls={null_count}  tokens={tok['input_tokens']}+{tok['output_tokens']}")
            summary_rows.append((pdf_path.name, result["sources_used"], len(flags), null_count, tok))
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            summary_rows.append((pdf_path.name, [], -1, -1, {}))

    # ── summary table ──────────────────────────────────────────────────────────
    print()
    w = 72
    print("=" * w)
    print(f"{'FORM':<24} {'SOURCES':<26} {'FLAGS':>5} {'NULLS':>5} {'IN+OUT TOKENS':>13}")
    print("-" * w)
    for name, sources, flags, nulls, tok in summary_rows:
        src = ",".join(sources) if sources else "—"
        tokens = (
            f"{tok['input_tokens']}+{tok['output_tokens']}"
            if tok
            else "ERROR"
        )
        flag_s = str(flags) if flags >= 0 else "ERR"
        null_s = str(nulls) if nulls >= 0 else "ERR"
        print(f"{name:<24} {src:<26} {flag_s:>5} {null_s:>5} {tokens:>13}")
    print("=" * w)


if __name__ == "__main__":
    main()

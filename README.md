# ACORD 25 Extraction POC

Proof-of-concept for automating the reading of **ACORD 25 Certificate of Liability Insurance** forms — the single-page documents that contractors, vendors, and tenants routinely submit to prove they carry coverage. Processing these manually is a high-volume, low-margin task that companies like [FurtherAI](https://www.further.ai) are building toward automating. This POC tests how well a multimodal LLM can extract the 18 structured fields that underwriters care about.

---

## Forms tested

Eight real-world ACORD 25 PDFs collected from public government procurement portals. Ground-truth labels were committed before any model run (commit `cbb41ce`).

| # | Form | Holder / context | Notes |
|---|------|------------------|-------|
| 1 | `data/forms/01_kennesaw.pdf` | City of Kennesaw, GA | Filled |
| 2 | `data/forms/02_mdot.pdf` | Michigan DOT | Filled, AcroForm fields |
| 3 | `data/forms/03_nyc.pdf` | NYC grant requirement | Filled |
| 4 | `data/forms/04_ucf.pdf` | University of Central Florida | Filled, placeholder values |
| 5 | `data/forms/05_seattle.pdf` | City of Seattle | **Blank control** — excluded from accuracy |
| 6 | `data/forms/06_tampa.pdf` | City of Tampa | Filled |
| 7 | `data/forms/07_nps.pdf` | National Park Service | **Blank control** — excluded from accuracy |
| 8 | `data/forms/08_syracuse.pdf` | Syracuse University | Filled, template artefacts |

PDFs are not included in this repository. The sample forms belong to their respective publishers and to ACORD and are not redistributed here. See `scripts/download_forms.sh` to fetch them from their original public sources.

---

## Method

Each PDF is processed through three parallel sources: pdfplumber extracts the text layer, pypdf extracts any AcroForm field values, and pymupdf renders the certificate page as a 150 dpi PNG. All three are sent to `claude-sonnet-4-6` via a forced tool-call that returns the 18 extraction fields plus a verbatim evidence quote for each non-null value. A deterministic validator then checks structural consistency (date ordering, NAIC format, duplicate policy numbers, evidence containing placeholder characters). Ground truth is compared with ISO-normalized dates, stripped money integers, and fuzzy name matching (≥ 90 ratio).

---

## Results

### Accuracy — final runs (prompt frozen, default sampling) — in-sample

Evaluated on the 6 filled forms, 18 fields each. Blank controls (05\_seattle, 07\_nps) are excluded from accuracy but included in the hallucination count.

| Metric | Value |
|--------|-------|
| Strict accuracy | **89.8%** |
| Lenient accuracy | **96.3%** |
| Hallucination rate | 1 of 58 null-labeled slots per run |

The 58 null-labeled slots are the fields whose ground-truth value is null: 24 across the 6 filled forms and 34 across the 2 blank controls (which label every field null). The model hallucinated a value in 1 of those 58 slots per run. Note that `04_ucf` `certificate_date` — where the model fabricated `2001-01-01` from the masked placeholder `01/01/20**` — is a second invented value that this metric does not count, because the ground-truth label for that field is the placeholder string, not null.

> **Strict**: exact/fuzzy match required.
> **Lenient**: a placeholder ground-truth value (e.g. `01/01/20**`, `#####`) paired with a null prediction counts as correct, because the model correctly declined to invent a value.

**Per-form breakdown**

| Form | Strict | Lenient |
|------|--------|---------|
| 01\_kennesaw | 94.4% | 94.4% |
| 02\_mdot | 100.0% | 100.0% |
| 03\_nyc | 100.0% | 100.0% |
| 04\_ucf | 77.8% | 94.4% |
| 06\_tampa | 100.0% | 100.0% |
| 08\_syracuse | 66.7% | 88.9% |

### Run history

| Run | Strict | Lenient | Prompt change |
|-----|--------|---------|---------------|
| run1 — baseline | 90.7% | 97.2% | No prompt engineering |
| run2 | 88.9% | 96.3% | Added a rule to concatenate AcroForm address sub-fields for `certificate_holder`. Fixed `02_mdot`; the rule applied too broadly and caused three regressions (`03_nyc` insured\_name, `04_ucf` insured\_name, `04_ucf` producer\_name). |
| final a/b/c | **89.8%** | **96.3%** | Scoped the concatenation rule to `certificate_holder` only; added an explicit constraint that all other fields are name-only. Prompt frozen, default sampling; all three runs produced identical outputs. |

---

## Three hardest failures

### 1. `01_kennesaw` — `auto_policy_number`

The GL policy number `XYZ1234567` appears in the ACORD 25 auto row of this form. The correct answer is null — there is no separate auto policy; the number belongs only to the GL line. The model copied it across all three final runs.

| | |
|---|---|
| Expected | `null` |
| Extracted | `XYZ1234567` |
| Root cause | Model read the GL number as applying to auto coverage |

![01_kennesaw auto_policy_number](docs/failures/01_kennesaw_auto_policy_number_final.png)

---

### 2. `04_ucf` — `certificate_date`

The form uses the placeholder date `01/01/20**`. The model completed it to `2001-01-01` even though its own evidence quote shows the mask characters. This is an instruction-following failure: the prompt says to return null for placeholder values, but the model resolved the mask anyway.

All runs used default sampling. Run2 returned null for this field, but run1 and all three final runs returned `2001-01-01`, so the model is inconsistent on this field — the run2 null is consistent with sampling variance, not a reliable improvement.

| | |
|---|---|
| Expected | `01/01/20**` (placeholder → lenient pass if null) |
| Extracted | `2001-01-01` |
| Evidence quote | `01/01/20**` |
| Root cause | Model resolved a masked date despite the explicit null-for-placeholder rule |

![04_ucf certificate_date](docs/failures/04_ucf_certificate_date_final.png)

---

### 3. `02_mdot` — `certificate_holder` (found run1, fixed run2)

This was a pipeline gap, not a prompt-following failure. The certificate holder address in this form is stored across four AcroForm sub-fields (`FullName`, `MailingAddress_LineOne`, `MailingAddress_LineTwo`, `CityName`). Run1 passed all four to the model but gave no instruction on how to combine them, so the model used only `FullName`. A prompt rule added in run2 instructed concatenation in order, producing the full address.

| | Run 1 | Run 2 |
|---|---|---|
| Extracted | `State of Michigan` | `State of Michigan / Attn: Department of Transportation…` |
| Strict match | False | True |

| Before fix | After fix |
|---|---|
| ![run1](docs/failures/02_mdot_certificate_holder_run1.png) | ![run2](docs/failures/02_mdot_certificate_holder_run2.png) |

---

## Label and metric ambiguities

These are not model failures — they reflect genuine ambiguity in the ground truth or metric design.

**`08_syracuse` — `producer_name`**  
The Syracuse form is a partially-filled template. The producer box contains the printed text "Broker Information" rather than a real agency name. Ground truth is `Broker Information` (what the form says); the model returns null, correctly recognising it is not a real value. This is a strict miss and a lenient miss, because "Broker Information" does not match any of the placeholder patterns (`*`, `#`, `XXX`) that trigger the lenient rule. The label is debatable.

**`08_syracuse` — `additional_insured_checked`**  
The checkbox exists in the form but has no filled state. Ground truth is `false`; the model returns null in all final runs. The distinction between "unchecked" and "not visible / not applicable" is genuine, and the `false` label is an editorial interpretation.

---

## Validators

Two structural checks were added after observing run1 failures on the same forms (see Limitations). They were applied retrospectively to the stored JSON outputs of run1, run2, and the final runs — no API calls were re-run. The TP/FP/FN figures below come from that retrospective pass on the already-saved extraction results.

1. **Same policy number on different coverage lines** — flags when `auto_policy_number`, `umbrella_policy_number`, or `wc_policy_number` equals `gl_policy_number`. Fires on the `01_kennesaw` auto error above.
2. **Ungrounded value** — flags when a field is non-null but its evidence quote contains placeholder mask characters (`**`, `##`, `XXX`, or a digit immediately followed by `*`). A lone `#` (as in a "NAIC #" column header) does not trigger it. Fires on the `04_ucf` certificate\_date error above.

**Validator performance**

| Run | TP | FP | FN |
|-----|----|----|-----|
| run1 | 1 | 0 | 9 |
| run2 | 0 | 0 | 12 |
| final\_a / b / c | 2 | 0 | 9 |

Run1 had one false positive before the regex was corrected: the original pattern treated the `#` in `NAIC # 12345` as a placeholder character, flagging a correctly extracted NAIC number. The pattern was tightened to require two or more consecutive `#` characters or a digit immediately followed by `*`.

The two true positives show that these failures are detectable from the model's own output — the same-policy-number check needs no external reference, and the ungrounded-value check uses only the evidence the model provided. This does not mean the checks generalise; they were designed by looking at the failures.

---

## Limitations

- **Sample size**: 6 scored forms from public government portals. Results are not representative of the full distribution of ACORD 25 variants in production.
- **One labeler**: all ground-truth labels were written by the same person who wrote the extraction code, with no independent review.
- **Labels committed before model ran**: commit `cbb41ce` predates any API call, which prevents label-fitting to model outputs. However, the forms were chosen before labeling, and selection bias cannot be ruled out.
- **Placeholder labeling and the lenient metric**: the decision to label `01/01/20**` as a placeholder (rather than requiring the model to output the literal string) is an editorial judgment that lowers the apparent error count. The choice is stated explicitly but reasonable people may disagree.
- **Weak stability signal from the final runs**: all runs used default sampling. The three final runs (`final_a`, `final_b`, `final_c`) produced identical outputs on every field, which is a weak stability signal from only 3 runs — not a demonstration that the model is deterministic. Differences between run1 and run2 combine a prompt change with unmeasured sampling variance, so the accuracy delta between those two runs cannot be attributed solely to the prompt.
- **Prompt and validators fit to run1**: the concatenation rule, the name-only constraint, the same-policy-number check, and the ungrounded-value check were all designed after observing run1 on these same forms. The final accuracy numbers are in-sample with respect to those changes.
- **Model used to assist label checking**: `claude-sonnet-4-6` — the same model used for extraction — was used during development to sanity-check a subset of the ground-truth labels. This introduces a potential circularity.

---

## Setup

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then paste your ANTHROPIC_API_KEY
bash scripts/download_forms.sh   # fetches the 8 PDFs into data/forms/
```

```
src/              # extraction pipeline
data/ground_truth/# hand-labeled YAML files (committed before any model run)
outputs/          # extraction results (gitignored)
docs/             # evaluation report and failure crops
```

Run extraction on all forms:

```bash
PYTHONPATH=. python scripts/run.py --mode both --output-dir outputs/run1 data/forms/*.pdf
```

Re-run evaluation on existing outputs (no API calls):

```bash
PYTHONPATH=. python src/evaluate.py
```

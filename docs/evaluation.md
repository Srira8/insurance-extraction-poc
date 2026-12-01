# ACORD 25 Extraction Evaluation

Generated: 2026-11-30

---

## Final Evaluation (3 runs: final\_a, final\_b, final\_c)

> Lenient accuracy counts a placeholder GT + null prediction as **correct**.
> Strict accuracy counts it as wrong.

### Aggregate Accuracy

| Metric | Mean | Min | Max |
|--------|------|-----|-----|
| Strict accuracy  | 89.8% | 89.8% | 89.8% |
| Lenient accuracy | 96.3% | 96.3% | 96.3% |
| Hallucination rate (174 null slots, 3 runs) | 1.7% | — | — |

### Per-Form Mean Accuracy

| Form | Strict mean | Lenient mean |
|------|-------------|--------------|
| 01_kennesaw | 94.4% | 94.4% |
| 02_mdot | 100.0% | 100.0% |
| 03_nyc | 100.0% | 100.0% |
| 04_ucf | 77.8% | 94.4% |
| 06_tampa | 100.0% | 100.0% |
| 08_syracuse | 66.7% | 88.9% |

### Unstable Fields  (0 across 3 runs)

*No unstable fields — all 3 runs agreed on every form+field.*

### Systematic Errors  (4 fields, lenient-fail in all 3 runs)

| Form | Field | GT | Extracted (run a) | Root cause |
|------|-------|----|-------------------|------------|
| 01_kennesaw | auto_policy_number | `null` | `XYZ1234567` | layout  |
| 04_ucf | certificate_date | `01/01/20**` | `2001-01-01` | placeholder  |
| 08_syracuse | producer_name | `Broker Information` | `null` | layout  |
| 08_syracuse | additional_insured_checked | `False` | `null` | checkbox ⚠ ambiguous |

### Run 2 Failure Cases (systematic errors, lenient-fail in all 3 runs)

#### 1. `08_syracuse` — `additional_insured_checked`

| | Value |
|---|---|
| Expected | `False` |
| Extracted | `null` |
| Evidence | (none) |
| Root cause | **checkbox** |
| Predictions | final_a: `null` · final_b: `null` · final_c: `null` |


> ⚠ **Label ambiguous**: Blank template form: the ADDL INSD checkbox has no filled state. GT 'false' is an editorial interpretation, not read from a completed form. The description field mentions additional-insured language, so both true and false are defensible — treat evaluation of this field as advisory only.

![08_syracuse additional_insured_checked](failures/08_syracuse_additional_insured_checked_final.png)

#### 2. `08_syracuse` — `producer_name`

| | Value |
|---|---|
| Expected | `Broker Information` |
| Extracted | `null` |
| Evidence | (none) |
| Root cause | **layout** |
| Predictions | final_a: `null` · final_b: `null` · final_c: `null` |


![08_syracuse producer_name](failures/08_syracuse_producer_name_final.png)

#### 3. `04_ucf` — `certificate_date`

| | Value |
|---|---|
| Expected | `01/01/20**` |
| Extracted | `2001-01-01` |
| Evidence | 01/01/20** |
| Root cause | **placeholder** |
| Predictions | final_a: `2001-01-01` · final_b: `2001-01-01` · final_c: `2001-01-01` |


![04_ucf certificate_date](failures/04_ucf_certificate_date_final.png)


---

## Validator Performance

| Run | TP | FP | FN |
|-----|----|----|-----|
| run1 | 1 | 0 | 9 |
| run2 | 0 | 0 | 12 |
| final_a | 2 | 0 | 9 |
| final_b | 2 | 0 | 9 |
| final_c | 2 | 0 | 9 |

*No false positives.*

---

## Documented Fix: `02_mdot` — `certificate_holder`  (found run 1 → fixed run 2)

**Fix:** Prompt rule 8 (scoped to certificate_holder): concatenate AcroForm address sub-fields (FullName + LineOne + LineTwo + CityName) into a single string.

| | Run 1 | Run 2 |
|---|---|---|
| Extracted | `State of Michigan` | `State of Michigan
Attn: Department of Transportation, Office of Rail
4…` |
| Strict match | False | True |

| Run 1 (before fix) | Run 2 (after fix) |
|---|---|
| ![run1 crop](failures/02_mdot_certificate_holder_run1.png) | ![run2 crop](failures/02_mdot_certificate_holder_run2.png) |

---

## Run 1 → Run 2 Changes (historical)

**2 fixed · 3 regressed · 1 lenient-improved**

| Form | Field | Direction | Run 1 | Run 2 |
|------|-------|-----------|-------|-------|
| 02_mdot | certificate_holder | **fixed** | `State of Michigan` | `State of Michigan / Attn: Departmen` |
| 03_nyc | insured_name | **regressed** | `GRANTEE ORGANIZATION` | `GRANTEE ORGANIZATION NAME STREET AD` |
| 04_ucf | insured_name | **regressed** | `Company A` | `Company A / 567 Unknown Circle / Yo` |
| 04_ucf | producer_name | **regressed** | `Insurance Agency, Inc.` | `Insurance Agency, Inc. / 1234 No Na` |
| 04_ucf | certificate_date | **lenient-improved** | `2001-01-01` | `null` |
| 05_seattle | additional_insured_checked | **fixed** | `null` | `False` |
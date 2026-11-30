# insurance-extraction-poc

Proof-of-concept for extracting structured fields from ACORD 25 Certificate of Liability Insurance forms using Claude.

## Setup

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Structure

```
src/              # extraction pipeline code
data/forms/       # input PDF forms
data/ground_truth/# manually verified field values
outputs/          # extraction results (gitignored)
```

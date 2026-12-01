#!/usr/bin/env bash
# Download the 8 sample ACORD 25 PDFs into data/forms/.
#
# Each URL below points to the original public source for that form.
# The forms are not redistributed in this repository; they belong to
# their respective publishers and to ACORD.
#
# Usage:
#   bash scripts/download_forms.sh

set -euo pipefail

DEST="$(cd "$(dirname "$0")/.." && pwd)/data/forms"
mkdir -p "$DEST"

# ---------------------------------------------------------------------------
# Set each URL to the original public location of the PDF.
# Source organisations are listed alongside each entry.
# ---------------------------------------------------------------------------

declare -A FORMS=(
  # City of Kennesaw, GA — vendor insurance requirements page
  ["01_kennesaw.pdf"]="INSERT_URL"

  # Michigan Department of Transportation — procurement portal
  ["02_mdot.pdf"]="INSERT_URL"

  # City of New York — grant / contractor insurance sample
  ["03_nyc.pdf"]="INSERT_URL"

  # University of Central Florida — vendor / contractor requirements
  ["04_ucf.pdf"]="INSERT_URL"

  # City of Seattle — contractor insurance requirements page
  ["05_seattle.pdf"]="INSERT_URL"

  # City of Tampa — vendor / contractor insurance sample
  ["06_tampa.pdf"]="INSERT_URL"

  # National Park Service — contractor insurance requirements
  ["07_nps.pdf"]="INSERT_URL"

  # Syracuse University — vendor / contractor insurance sample
  ["08_syracuse.pdf"]="INSERT_URL"
)

# ---------------------------------------------------------------------------

any_missing=false
for filename in "${!FORMS[@]}"; do
  url="${FORMS[$filename]}"
  if [[ "$url" == "INSERT_URL" ]]; then
    echo "SKIP  $filename  (URL not set — edit this script to add it)"
    any_missing=true
    continue
  fi
  dest_path="$DEST/$filename"
  if [[ -f "$dest_path" ]]; then
    echo "EXISTS  $dest_path"
  else
    echo "FETCH  $filename"
    curl -fsSL --retry 3 -o "$dest_path" "$url"
    echo "  -> $dest_path"
  fi
done

if $any_missing; then
  echo ""
  echo "One or more URLs are not set. Edit the FORMS array in this script"
  echo "and re-run to fetch the missing files."
  exit 1
fi

echo ""
echo "All forms present in $DEST"

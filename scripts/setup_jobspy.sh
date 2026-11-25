#!/usr/bin/env bash
# One-time: gives the bot its own Python folder (.venv) with JobSpy, the scraper for LinkedIn, Indeed and Bayt.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
if ! python3 -m venv .venv 2>/dev/null; then
  rm -rf .venv
  echo "Python's venv module is missing. Install it first, then run this script again:"
  echo "  sudo apt install python3-venv"
  exit 1
fi
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt python-jobspy
.venv/bin/python -c "import jobspy; print('JobSpy installed. LinkedIn / Indeed / Bayt are included from the next search.')"

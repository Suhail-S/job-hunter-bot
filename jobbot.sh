#!/usr/bin/env bash
# Runs the bot with the project's own Python if scripts/setup_jobspy.sh created one, else the system Python.
cd "$(dirname "$(readlink -f "$0")")" || exit 1
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
exec "$PY" -m jobbot "$@"

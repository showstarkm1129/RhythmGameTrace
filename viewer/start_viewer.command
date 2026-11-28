#!/bin/bash
cd "$(dirname "$0")"
if command -v python3 >/dev/null 2>&1; then PY=python3; else PY=python; fi
"$PY" launch_viewer.py
status=$?
if [ $status -ne 0 ]; then
  echo
  echo "launch_viewer.py failed (exit $status). Press Return to close."
  read -r
fi

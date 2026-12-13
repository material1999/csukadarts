"""
Regenerates all static data used by the site.

Usage (from anywhere):

    python scripts/update_data.py

Workflow after a new round:
  1. add public/results/<year>/roundN.csv
  2. add the round's rows to public/results/bonus_points.csv
  3. run this script
"""

import runpy
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

STEPS = [
    "merge_matches.py",       # round CSVs -> matches.csv
    "generate_results.py",    # results.json
    "generate_standings.py",  # standings.json
    "generate_players.py",    # players.json
    "generate_head_to_head.py",  # head_to_head.json
    "generate_records.py",    # records.json
    "generate_home.py",       # home.json
]

for step in STEPS:
    print(f"==> {step}")
    runpy.run_path(str(SCRIPTS_DIR / step), run_name="__main__")

print("\nAll data updated.")

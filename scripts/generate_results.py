# -------------------------
# Imports
# -------------------------

import pandas as pd
import json

from utils import (
    MATCHES_FILE,
    BONUS_FILE,
    OUTPUT_FILES,
    prepare_data,
    calculate_round_group,
    calculate_round_results,
    calculate_round_info,
    calculate_season_standings,
)

# -------------------------
# Load data
# -------------------------

matches = pd.read_csv(
    MATCHES_FILE,
    sep=";"
)

bonus_points = pd.read_csv(
    BONUS_FILE,
    sep=";"
)

# -------------------------
# Prepare data
# -------------------------

matches, bonus_points = prepare_data(
    matches,
    bonus_points,
)

# -------------------------
# Generate results
# -------------------------

results_df = {}

for season, round in (
    matches[["season", "round"]]
    .drop_duplicates()
    .sort_values(["season", "round"])
    .itertuples(index=False)
):

    season_key = str(season)
    round_key = str(round)

    results_df.setdefault(season_key, {})

    round_matches = matches[
        (matches["season"] == season) &
        (matches["round"] == round)
    ][
        [
            "phase",
            "player1_id",
            "player1_score",
            "player2_id",
            "player2_score",
        ]
    ]

    # season table after this round and the round before it
    table_after = calculate_season_standings(
        int(season),
        matches,
        bonus_points,
        until_round=int(round),
    )

    table_before = (
        calculate_season_standings(
            int(season),
            matches,
            bonus_points,
            until_round=int(round) - 1,
        ).set_index("player_id")["#"].to_dict()
        if int(round) > 1 else {}
    )

    season_after = []

    for row in table_after.itertuples():

        before = table_before.get(row.player_id)

        season_after.append({
            "#": int(row._1),
            "player_id": row.player_id,
            "total_points": int(row.total_points),
            # places gained in this round (negative = dropped)
            "move": None if before is None else int(before - row._1),
        })

    climbs = [
        row for row in season_after
        if row["move"] is not None and row["move"] > 0
    ]

    results_df[season_key][round_key] = {
        "info": calculate_round_info(
            int(season),
            int(round),
            matches,
            bonus_points
        ),
        "matches": round_matches.to_dict(
            orient="records"
        ),
        "group": calculate_round_group(
            int(season),
            int(round),
            matches
        ).to_dict(orient="records"),
        # the season table after this round
        "season_after": season_after,
        "season_summary": {
            "leader": season_after[0]["player_id"],
            "leader_points": season_after[0]["total_points"],
            "gap_to_second": (
                season_after[0]["total_points"]
                - season_after[1]["total_points"]
                if len(season_after) > 1 else None
            ),
            "biggest_climb": (
                max(climbs, key=lambda row: row["move"])
                if climbs else None
            ),
        },
        "results": calculate_round_results(
            int(season),
            int(round),
            matches,
            bonus_points
        ).to_dict(orient="records"),
    }

# -------------------------
# Save results
# -------------------------

with open(
    OUTPUT_FILES["results"],
    "w",
    encoding="utf-8"
) as f:
    json.dump(
        results_df,
        f,
        indent=2,
        ensure_ascii=False,
    )

print("Results generated successfully.")
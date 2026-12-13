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
    calculate_round_results,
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
# Current season
# -------------------------

current_season = matches["season"].max()

# -------------------------
# Last round
# -------------------------

last_round = (
    matches[
        matches["season"] == current_season
    ]["round"]
    .max()
)

last_round_winner = calculate_round_results(
    current_season,
    last_round,
    matches,
    bonus_points,
)["player_id"].values[0]

last_round_runner_up = calculate_round_results(
    current_season,
    last_round,
    matches,
    bonus_points,
)["player_id"].values[1]

# -------------------------
# Current standings
# -------------------------

standings = calculate_season_standings(
    current_season,
    matches,
    bonus_points,
).head(5)

standings = standings[
    [
        "#",
        "player_id",
        "nights_won",
        "matches_won",
        "leg_difference",
        "legs_won",
        "total_points",
    ]
]

# -------------------------
# Extra content for the home page
# (taken from the files the other scripts generated)
# -------------------------

def read_generated(key):
    with open(OUTPUT_FILES[key], encoding="utf-8") as f:
        return json.load(f)


results = read_generated("results")
players = read_generated("players")
season_key = str(int(current_season))

# the latest round: podium, facts and the season table after it
latest = results[season_key][str(int(last_round))]

latest_round = {
    "season": int(current_season),
    "round": int(last_round),
    **latest["info"],
    "season_summary": latest["season_summary"],
}

# the last 5 rounds (newest first) with their podium
recent_rounds = []

for season_name in sorted(results, reverse=True):
    for round_name in sorted(results[season_name], key=int, reverse=True):

        info = results[season_name][round_name]["info"]

        recent_rounds.append({
            "season": int(season_name),
            "round": int(round_name),
            "date": info["date"],
            "players": info["number_of_players"],
            **info["podium"],
        })

recent_rounds = recent_rounds[:5]

# players of the current season whose trend over the last rounds is up
rising = [
    {
        "player_id": player_id,
        "average": data["form"]["trend"]["recentAverage"],
        "earlier": data["form"]["trend"]["earlierAverage"],
    }
    for player_id, data in players.items()
    if data["form"]["trend"]
    and data["form"]["trend"]["direction"] == "up"
    and any(
        r["season"] == int(current_season)
        for r in data["form"]["lastRounds"]
    )
]

rising.sort(key=lambda row: row["average"])

# the opposite: players of the current season whose recent rounds are
# clearly worse than before, the biggest drop first
falling = [
    {
        "player_id": player_id,
        "average": data["form"]["trend"]["recentAverage"],
        "earlier": data["form"]["trend"]["earlierAverage"],
    }
    for player_id, data in players.items()
    if data["form"]["trend"]
    and data["form"]["trend"]["direction"] == "down"
    and any(
        r["season"] == int(current_season)
        for r in data["form"]["lastRounds"]
    )
]

falling.sort(key=lambda row: row["earlier"] - row["average"])

# the players of the current season
season_players = [
    row["player_id"]
    for row in calculate_season_standings(
        current_season,
        matches,
        bonus_points,
    ).to_dict(orient="records")
]

# -------------------------
# Generate home
# -------------------------

home = {
    "season": int(current_season),
    "last_round": int(last_round),
    "last_round_winner": str(last_round_winner),
    "last_round_runner_up": str(last_round_runner_up),
    "standings": standings.to_dict(
        orient="records"
    ),
    "latest_round": latest_round,
    "recent_rounds": recent_rounds,
    "rising": rising[:3],
    "falling": falling[:3],
    "season_players": season_players,
}

# -------------------------
# Save home
# -------------------------

with open(
    OUTPUT_FILES["home"],
    "w",
    encoding="utf-8"
) as f:

    json.dump(
        home,
        f,
        indent=2,
        ensure_ascii=False,
    )

print("Home generated successfully.")
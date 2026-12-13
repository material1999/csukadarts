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
    calculate_season_standings,
    calculate_season_info,
    calculate_round_info,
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
# Generate standings
# -------------------------

standings_df = {}

seasons = (
    matches["season"]
    .drop_duplicates()
    .sort_values()
)

def calculate_season_overview(season, info, table):
    """
    Round-by-round list and season highlights for the standings page.
    Everything is calculated here so the site only displays it.
    """

    history = info["history"]
    round_numbers = sorted({row["round"] for row in history})

    rounds = []
    leaders = []
    winners = {}
    race = {}

    for round_number in round_numbers:

        round_info = calculate_round_info(
            season, round_number, matches, bonus_points
        )

        # leader of the whole season after this round (the leader
        # does not have to take part in every round)
        leader_table = calculate_season_standings(
            season,
            matches,
            bonus_points,
            until_round=round_number,
        )

        leaders.append(leader_table.iloc[0]["player_id"])

        # position and points of every player after this round
        race[round_number] = {
            row["player_id"]: {
                "position": int(row["#"]),
                "total_points": int(row["total_points"]),
            }
            for _, row in leader_table.iterrows()
        }

        podium = round_info["podium"]
        winners[round_number] = podium["winner"]

        rounds.append({
            "round": round_number,
            "date": round_info["date"],
            "players": round_info["number_of_players"],
            "matches_played": round_info["matches_played"],
            "winner": podium["winner"],
            "second": podium["second"],
            "third": podium["third"],
            "180s": round_info["180s"],
            "180s_by": round_info["180s_by"],
            "highest_checkout": round_info["highest_checkout"],
            "highest_checkout_by": round_info["highest_checkout_by"],
        })

    # ---- highlights ----------------------------------------

    def top(counter):
        """Players with the highest count (ties included)."""
        if not counter:
            return None

        best = max(counter.values())

        return {
            "count": best,
            "player_ids": [
                player_id for player_id, count in counter.items()
                if count == best
            ],
        }

    win_counts = {}

    for winner in winners.values():
        win_counts[winner] = win_counts.get(winner, 0) + 1

    best_round = max(
        history,
        key=lambda row: (row["round_total_points"], -row["round"]),
    )

    climbs = [
        row for row in history if row["position_change"] is not None
    ]

    biggest_climb = max(
        climbs,
        key=lambda row: (row["position_change"], -row["round"]),
        default=None,
    )

    # the position after each round, to find the longest time at #1
    leader_rounds = {}

    for leader_id in leaders:
        leader_rounds[leader_id] = leader_rounds.get(leader_id, 0) + 1

    lead_changes = sum(
        1 for previous, current in zip(leaders, leaders[1:])
        if previous != current
    )

    first, second = table[0], (table[1] if len(table) > 1 else None)

    highlights = {
        "leader": {
            "player_id": first["player_id"],
            "total_points": first["total_points"],
            "gap_to_second": (
                first["total_points"] - second["total_points"]
                if second else None
            ),
        },
        "rounds_won": top(win_counts),
        "different_winners": len(win_counts),
        "lead_changes": lead_changes,
        "longest_at_top": top(leader_rounds),
        "best_round": {
            "player_id": best_round["player_id"],
            "round": best_round["round"],
            "points": best_round["round_total_points"],
        },
        "biggest_climb": (
            {
                "player_id": biggest_climb["player_id"],
                "round": biggest_climb["round"],
                "places": biggest_climb["position_change"],
                "position": biggest_climb["position"],
            }
            if biggest_climb and biggest_climb["position_change"] > 0
            else None
        ),
        "average_players": round(
            sum(item["players"] for item in rounds) / len(rounds), 1
        ),
        "matches_per_round": round(
            info["matches_played"] / len(rounds), 1
        ),
        "most_matches_won": top({
            row["player_id"]: row["matches_won"] for row in table
        }),
        "most_finals": top({
            row["player_id"]: row["finals"] for row in table
        }),
        "most_180s": top(dict(info["180s_by"])),
        "best_leg_difference": top({
            row["player_id"]: row["leg_difference"] for row in table
        }),
    }

    return rounds, highlights, race


for season in seasons:

    season_key = str(season)

    info = calculate_season_info(
        int(season),
        matches,
        bonus_points,
    )

    table = calculate_season_standings(
        int(season),
        matches,
        bonus_points,
    ).to_dict(orient="records")

    # extra columns for the standings page
    last_round = max(row["round"] for row in info["history"])

    previous_table = (
        calculate_season_standings(
            int(season),
            matches,
            bonus_points,
            until_round=last_round - 1,
        ).set_index("player_id")["#"].to_dict()
        if last_round > 1 else {}
    )

    rounds_played = {}

    for row in info["history"]:
        rounds_played[row["player_id"]] = (
            rounds_played.get(row["player_id"], 0) + 1
        )

    for row in table:

        previous = previous_table.get(row["player_id"])

        row["rounds_played"] = rounds_played.get(row["player_id"], 0)

        # places gained since the previous round (negative = dropped)
        row["move"] = (
            None if previous is None else int(previous - row["#"])
        )

        row["win_rate"] = (
            round(row["matches_won"] / row["matches_played"] * 100, 2)
            if row["matches_played"] else None
        )

        row["leg_win_rate"] = (
            round(row["legs_won"] / row["legs_played"] * 100, 2)
            if row["legs_played"] else None
        )

    rounds_list, highlights, race = calculate_season_overview(
        int(season), info, table
    )

    standings_df[season_key] = {
        "info": info,
        "standings": table,
        "rounds": rounds_list,
        "highlights": highlights,
        "race": race,
    }

# -------------------------
# Save standings
# -------------------------

with open(
    OUTPUT_FILES["standings"],
    "w",
    encoding="utf-8"
) as f:
    json.dump(
        standings_df,
        f,
        indent=2,
        ensure_ascii=False,
    )

print("Standings generated successfully.")

# -------------------------
# All-time standings
# -------------------------
# Every number of the season tables added up. The order is the same
# as in a season: total points, round points, leg difference, legs won.

SUMMED = [
    "nights_won", "finals", "semi_finals",
    "matches_played", "matches_won", "matches_lost",
    "legs_played", "legs_won", "legs_lost", "leg_difference",
    "points", "bonus_points", "total_points", "rounds_played",
]

totals = {}

for season_key, season_data in standings_df.items():

    for row in season_data["standings"]:

        player = totals.setdefault(row["player_id"], {
            "player_id": row["player_id"],
            "seasons_played": 0,
            "seasons": [],
            **{key: 0 for key in SUMMED},
        })

        for key in SUMMED:
            player[key] += row[key]

        player["seasons_played"] += 1
        player["seasons"].append({
            "season": season_key,
            "position": row["#"],
            "total_points": row["total_points"],
        })

all_time_table = sorted(
    totals.values(),
    key=lambda row: (
        -row["total_points"],
        -row["points"],
        -row["leg_difference"],
        -row["legs_won"],
    ),
)

for position, row in enumerate(all_time_table, start=1):

    row["#"] = position

    row["win_rate"] = (
        round(row["matches_won"] / row["matches_played"] * 100, 2)
        if row["matches_played"] else None
    )

    row["leg_win_rate"] = (
        round(row["legs_won"] / row["legs_played"] * 100, 2)
        if row["legs_played"] else None
    )

# 180s hit in tournament rounds, all seasons
career_180s = {}

for season_data in standings_df.values():
    for player_id, count in season_data["info"]["180s_by"].items():
        career_180s[player_id] = career_180s.get(player_id, 0) + count

# champion of every season (the newest season is still in progress)
season_keys = list(standings_df)

champions = [
    {
        "season": season_key,
        "rounds": standings_df[season_key]["info"]["rounds"],
        "player_id": standings_df[season_key]["standings"][0]["player_id"],
        "total_points": standings_df[season_key]["standings"][0]["total_points"],
        "runner_up": standings_df[season_key]["standings"][1]["player_id"],
        "runner_up_points": standings_df[season_key]["standings"][1]["total_points"],
        "in_progress": season_key == season_keys[-1],
    }
    for season_key in season_keys
]


def top_record(values):
    """Players with the highest value (ties included)."""
    values = {k: v for k, v in values.items() if v is not None}

    if not values:
        return None

    best = max(values.values())

    return {
        "count": best,
        "player_ids": [k for k, v in values.items() if v == best],
    }


# finished seasons won per player
titles = {}

for champion in champions:
    if not champion["in_progress"]:
        titles[champion["player_id"]] = (
            titles.get(champion["player_id"], 0) + 1
        )

all_time = {
    "info": {
        "seasons": len(season_keys),
        "rounds": sum(v["info"]["rounds"] for v in standings_df.values()),
        "players": len(all_time_table),
        "matches_played": sum(v["info"]["matches_played"] for v in standings_df.values()),
        "legs_played": sum(v["info"]["legs_played"] for v in standings_df.values()),
        "180s": sum(career_180s.values()),
        "180s_by": career_180s,
        "highest_checkout": max(
            v["info"]["highest_checkout"] or 0 for v in standings_df.values()
        ),
        "highest_checkout_by": next(
            v["info"]["highest_checkout_by"]
            for v in standings_df.values()
            if v["info"]["highest_checkout"] == max(
                w["info"]["highest_checkout"] or 0
                for w in standings_df.values()
            )
        ),
    },
    "standings": all_time_table,
    "champions": champions,
    "highlights": {
        "most_points": top_record({r["player_id"]: r["total_points"] for r in all_time_table}),
        "most_nights_won": top_record({r["player_id"]: r["nights_won"] for r in all_time_table}),
        "most_finals": top_record({r["player_id"]: r["finals"] for r in all_time_table}),
        "most_matches_won": top_record({r["player_id"]: r["matches_won"] for r in all_time_table}),
        "most_seasons_won": top_record(titles),
        "most_180s": top_record(career_180s),
        "best_leg_difference": top_record({r["player_id"]: r["leg_difference"] for r in all_time_table}),
    },
}

with open(
    OUTPUT_FILES["all_time"],
    "w",
    encoding="utf-8"
) as f:
    json.dump(
        all_time,
        f,
        indent=2,
        ensure_ascii=False,
    )

print("All-time standings generated successfully.")


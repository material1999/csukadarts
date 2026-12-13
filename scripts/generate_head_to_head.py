# -------------------------
# Head to head
# -------------------------
# Every pair of players that has met at least once: the overall record,
# the record per season and phase, streaks and every meeting in the
# order it was played (matches.csv is in play order, so a group match
# and a semi-final / final of the same round are in the right order).
#
# Output: public/results/generated/head_to_head.json
#   players  all players, best all-time standing first
#   matrix   matrix[a][b] = record of a against b
#   pairs    pairs["a__b"] for a < b (alphabetical ids), full details

import json

import pandas as pd

from utils import (
    MATCHES_FILE,
    BONUS_FILE,
    OUTPUT_FILES,
    prepare_data,
)

matches = pd.read_csv(MATCHES_FILE, sep=";")
bonus_points = pd.read_csv(BONUS_FILE, sep=";")

matches, bonus_points = prepare_data(matches, bonus_points)

# the order of the file is the order of play
matches = matches.reset_index(drop=True)

with open(OUTPUT_FILES["all_time"], encoding="utf-8") as f:
    all_time = json.load(f)

players = [row["player_id"] for row in all_time["standings"]]

KNOCKOUT = {"semi", "bronze", "final"}


def percentage(part, whole):
    return round(part / whole * 100, 2) if whole else None


def streak(results):
    """Current run at the end of a list of winner ids."""
    if not results:
        return None

    length = 0

    for winner in reversed(results):
        if winner != results[-1]:
            break

        length += 1

    return {"player_id": results[-1], "length": length}


def longest_run(results, player_id):
    best = run = 0

    for winner in results:
        run = run + 1 if winner == player_id else 0
        best = max(best, run)

    return best


# ---- meetings per pair ---------------------------------------

meetings = {}

for row in matches.itertuples():

    a, b = sorted([row.player1_id, row.player2_id])

    # scores from the point of view of a (the alphabetically first)
    if row.player1_id == a:
        a_score, b_score = row.player1_score, row.player2_score
    else:
        a_score, b_score = row.player2_score, row.player1_score

    if a_score == b_score:
        winner = None
    else:
        winner = a if a_score > b_score else b

    meetings.setdefault((a, b), []).append({
        "date": row.date.strftime("%Y-%m-%d"),
        "season": int(row.season),
        "round": int(row.round),
        "phase": row.phase,
        "a_score": int(a_score),
        "b_score": int(b_score),
        "winner": winner,
    })


def record(items, a, b):
    """Wins and legs of a and b in a list of meetings."""
    a_legs = sum(m["a_score"] for m in items)
    b_legs = sum(m["b_score"] for m in items)

    return {
        "matches": len(items),
        "a_wins": sum(m["winner"] == a for m in items),
        "b_wins": sum(m["winner"] == b for m in items),
        "a_legs": a_legs,
        "b_legs": b_legs,
    }


pairs = {}
matrix = {player: {} for player in players}

for (a, b), items in meetings.items():

    overall = record(items, a, b)
    winners = [m["winner"] for m in items if m["winner"]]

    seasons = []

    for season in sorted({m["season"] for m in items}):
        seasons.append({
            "season": season,
            **record([m for m in items if m["season"] == season], a, b),
        })

    pairs[f"{a}__{b}"] = {
        "a": a,
        "b": b,
        **overall,
        "seasons": seasons,
        "group": record([m for m in items if m["phase"] == "group"], a, b),
        "knockout": record([m for m in items if m["phase"] in KNOCKOUT], a, b),
        "semi": record([m for m in items if m["phase"] == "semi"], a, b),
        "bronze": record([m for m in items if m["phase"] == "bronze"], a, b),
        "final": record([m for m in items if m["phase"] == "final"], a, b),
        "current_streak": streak(winners),
        "longest_streak": {
            a: longest_run(winners, a),
            b: longest_run(winners, b),
        },
        "meetings": items,
    }

    # matrix: record of each player against the other
    matrix.setdefault(a, {})[b] = {
        "matches": overall["matches"],
        "wins": overall["a_wins"],
        "losses": overall["b_wins"],
        "win_rate": percentage(overall["a_wins"], overall["matches"]),
    }
    matrix.setdefault(b, {})[a] = {
        "matches": overall["matches"],
        "wins": overall["b_wins"],
        "losses": overall["a_wins"],
        "win_rate": percentage(overall["b_wins"], overall["matches"]),
    }

# ---- overview highlights -------------------------------------

def top_pairs(key_fn):
    best = max(key_fn(pair) for pair in pairs.values())

    return {
        "value": best,
        "pairs": [
            [pair["a"], pair["b"]]
            for pair in pairs.values() if key_fn(pair) == best
        ],
    }


# the longest winning run of anyone against anyone, right now
active = [
    (pair["current_streak"]["length"], pair["current_streak"]["player_id"], pair)
    for pair in pairs.values()
    if pair["current_streak"]
]

longest_active = max(length for length, _, _ in active)

def margin(pair):
    return abs(pair["a_wins"] - pair["b_wins"])


def leader(pair):
    return pair["a"] if pair["a_wins"] > pair["b_wins"] else pair["b"]


# the most lopsided rivalry: the biggest difference in wins
biggest_margin = max(margin(pair) for pair in pairs.values())

# the longest winning run ever, in any pair (not only the current one)
longest_ever = max(
    max(pair["longest_streak"].values()) for pair in pairs.values()
)

# the closest rivalry: wins are level or one apart, most meetings first
close = [pair for pair in pairs.values() if margin(pair) <= 1]
most_close = max((pair["matches"] for pair in close), default=0)

most_finals = max(pair["final"]["matches"] for pair in pairs.values())

highlights = {
    "biggest_gap": {
        "margin": biggest_margin,
        "entries": [
            {
                "player_id": leader(pair),
                "opponent_id": pair["b"] if leader(pair) == pair["a"] else pair["a"],
                "wins": max(pair["a_wins"], pair["b_wins"]),
                "losses": min(pair["a_wins"], pair["b_wins"]),
            }
            for pair in pairs.values() if margin(pair) == biggest_margin
        ],
    },
    "longest_streak_ever": {
        "length": longest_ever,
        "entries": [
            {
                "player_id": player_id,
                "opponent_id": pair["b"] if player_id == pair["a"] else pair["a"],
            }
            for pair in pairs.values()
            for player_id, length in pair["longest_streak"].items()
            if length == longest_ever
        ],
    },
    "most_finals": {
        "value": most_finals,
        "pairs": [
            [pair["a"], pair["b"]]
            for pair in pairs.values()
            if pair["final"]["matches"] == most_finals
        ],
    },
    "closest": {
        "matches": most_close,
        "entries": [
            {
                "player_id": pair["a"],
                "opponent_id": pair["b"],
                "a_wins": pair["a_wins"],
                "b_wins": pair["b_wins"],
            }
            for pair in close if pair["matches"] == most_close
        ],
    },
    "most_played": top_pairs(lambda pair: pair["matches"]),
    "most_knockout": top_pairs(lambda pair: pair["knockout"]["matches"]),
    "most_legs": top_pairs(lambda pair: pair["a_legs"] + pair["b_legs"]),
    "longest_active_streak": {
        "length": longest_active,
        "entries": [
            {
                "player_id": winner,
                "opponent_id": pair["b"] if winner == pair["a"] else pair["a"],
            }
            for length, winner, pair in active if length == longest_active
        ],
    },
    "pairs": len(pairs),
}

with open(OUTPUT_FILES["head_to_head"], "w", encoding="utf-8") as f:
    json.dump(
        {
            "players": players,
            "matrix": matrix,
            "pairs": pairs,
            "highlights": highlights,
        },
        f,
        indent=1,
        ensure_ascii=False,
    )

print("Head to head generated successfully.")

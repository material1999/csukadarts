# -------------------------
# Records
# -------------------------
# All-time records of the league, built from the other generated files
# (results, standings, players, head to head) and matches.csv.
#
# Output: public/results/generated/records.json
#   night        best single nights of a player and the biggest rounds
#   streaks      runs over consecutive rounds (a missed round ends a run)
#   seasons      best player seasons and title races
#   rivalries    pairs of players
#   leaderboards career top lists
#
# A record is {label, value, unit?, note?, holders: [...]}; every holder
# is {player_ids, versus?, detail?, season?, round?} (a round link when
# `round` is set, a season link when only `season` is set).

import json

import pandas as pd

from utils import MATCHES_FILE, BONUS_FILE, OUTPUT_FILES, prepare_data

MAX_HOLDERS = 2
TOP = 5


def load(name):
    with open(OUTPUT_FILES[name], encoding="utf-8") as f:
        return json.load(f)


results = load("results")
standings = load("standings")
all_time = load("all_time")
players = load("players")
head_to_head = load("head_to_head")

matches = pd.read_csv(MATCHES_FILE, sep=";")
bonus = pd.read_csv(BONUS_FILE, sep=";")
matches, bonus = prepare_data(matches, bonus)
matches = matches.reset_index(drop=True)

# every round in the order it was played
rounds = [
    (season, int(round_no), results[season][round_no])
    for season in sorted(results)
    for round_no in sorted(results[season], key=int)
]


def record(label, value, holders, unit=None, note=None, cap=MAX_HOLDERS):
    """A record with its holders (all ties, newest first, capped; cap=None
    lists them all)."""
    holders = holders[::-1]

    out = {
        "label": label,
        "value": value,
        "holders": holders[:cap],
        "total": len(holders),
    }

    if unit:
        out["unit"] = unit

    if note:
        out["note"] = note

    return out


def best(rows, key, minimum=1):
    """The rows with the highest key (ties included), or None."""
    if not rows:
        return None

    top = max(key(r) for r in rows)

    if top < minimum:
        return None

    return top, [r for r in rows if key(r) == top]


# -------------------------
# Single night (one player in one round)
# -------------------------

player_nights = [
    {"season": season, "round": round_no, **row}
    for season, round_no, data in rounds
    for row in data["results"]
]


def night_record(label, key, unit=None, note=None):
    found = best(player_nights, key)

    if not found:
        return None

    value, rows = found

    return record(
        label,
        value,
        [
            {
                "player_ids": [r["player_id"]],
                "season": r["season"],
                "round": r["round"],
            }
            for r in rows
        ],
        unit,
        note,
    )


def nights_record(label, rows, cap=MAX_HOLDERS):
    """A card that counts the nights where something happened."""
    return record(
        label,
        len(rows),
        [{"player_ids": [r["player_id"]], "season": r["season"],
          "round": r["round"]} for r in rows],
        "night" if len(rows) == 1 else "nights",
        cap=cap,
    )


# every match of the night won
perfect_nights = [
    r for r in player_nights if r["matches_won"] and not r["matches_lost"]
]

# won the night, hit a 180 and had the highest checkout (shared counts too)
round_info = {(season, round_no): d["info"] for season, round_no, d in rounds}


def is_hat_trick(row):
    info = round_info[(row["season"], row["round"])]
    pid = row["player_id"]

    return (
        info["podium"]["winner"] == pid
        and info["180s_by"].get(pid, 0) > 0
        and pid in info["highest_checkout_by"]
    )


hat_tricks = [r for r in player_nights if is_hat_trick(r)]

night = [
    night_record("Most points in a night", lambda r: r["total_points"], "pts",
                 "Placement points plus bonus points."),
    night_record("Best leg difference in a night", lambda r: r["leg_difference"]),
    night_record("Most legs won in a night", lambda r: r["legs_won"], "legs"),
    night_record("Most matches won in a night", lambda r: r["matches_won"], "wins"),
    night_record("Most bonus points in a night", lambda r: r["bonus_points"], "pts"),
]


def round_record(label, key, unit=None):
    found = best(
        [{"season": s, "round": n, **d["info"]} for s, n, d in rounds],
        key,
    )

    if not found:
        return None

    value, rows = found

    return record(
        label,
        value,
        [{"player_ids": [], "season": r["season"], "round": r["round"]}
         for r in rows],
        unit,
    )


rounds_info = [
    round_record("Biggest round", lambda r: r["number_of_players"], "players"),
    round_record("Most matches in a round", lambda r: r["matches_played"], "matches"),
    round_record("Most legs in a round", lambda r: r["legs_played"], "legs"),
]

# the most 180s of a round, listing who threw them
found = best(
    [{"season": s, "round": n, **d["info"]} for s, n, d in rounds],
    lambda r: r["180s"],
)

if found:
    value, rows = found
    rounds_info.append(
        record(
            "Most 180s in a round",
            value,
            [
                {"player_ids": [pid], "season": r["season"],
                 "round": r["round"], "detail": f"{count}x"}
                for r in rows
                # fewest first: record() turns the list around
                for pid, count in sorted(r["180s_by"].items(), key=lambda x: x[1])
            ],
            cap=None,
        )
    )

# the highest checkout of a night, ever (every highest checkout is noted
# in bonus_points.csv; 180s are not checkouts)
checkout_rows = [
    {"season": s, "round": n, "player_id": pid, "value": d["info"]["highest_checkout"]}
    for s, n, d in rounds
    if d["info"]["highest_checkout"]
    for pid in d["info"]["highest_checkout_by"]
]

found = best(checkout_rows, lambda r: r["value"])

if found:
    value, rows = found
    rounds_info.append(
        record(
            "Highest checkout",
            value,
            [{"player_ids": [r["player_id"]], "season": r["season"],
              "round": r["round"]} for r in rows],
        )
    )

night += [r for r in rounds_info if r]
night += [
    nights_record("Hat tricks", hat_tricks),
    nights_record("Perfect nights", perfect_nights, cap=None),
]

# three per row on the page: special nights / matches and legs /
# checkout, bonus and 180s / the size of the round
NIGHT_ORDER = [
    "Hat tricks", "Perfect nights", "Most points in a night",
    "Most matches won in a night", "Most legs won in a night", "Best leg difference in a night",
    "Highest checkout", "Most bonus points in a night", "Most 180s in a round",
    "Biggest round", "Most matches in a round", "Most legs in a round",
]
night = sorted(
    (r for r in night if r), key=lambda r: NIGHT_ORDER.index(r["label"])
)

# -------------------------
# Streaks (consecutive rounds; a round a player missed ends the run)
# -------------------------

round_order = [(s, n) for s, n, _ in rounds]

podium_rank = {}
semi_players = {}

for season, round_no, data in rounds:
    key = (season, round_no)
    podium = data["info"]["podium"]
    podium_rank[key] = {
        podium["winner"]: 1,
        podium["second"]: 2,
        podium["third"]: 3,
    }
    semi_players[key] = {
        pid
        for m in data["matches"]
        if m["phase"] in ("semi", "final", "bronze")
        for pid in (m["player1_id"], m["player2_id"])
    }


def longest_run(player_id, test):
    best_len, best_end, run = 0, None, 0

    for key in round_order:
        if test(player_id, key):
            run += 1

            if run > best_len:
                best_len, best_end = run, (key, run)
        else:
            run = 0

    return best_len, best_end


def streak_record(label, test):
    runs = []

    for pid in players:
        length_, end = longest_run(pid, test)

        if length_ > 0:
            runs.append((length_, pid, end[0]))

    if not runs:
        return None

    top = max(r[0] for r in runs)

    if top < 2:
        return None

    first_of = lambda end, n: round_order[round_order.index(end) - n + 1]

    return record(
        label,
        top,
        [
            {
                "player_ids": [pid],
                "detail": f"{first_of(end, n)[0]} R{first_of(end, n)[1]} – "
                          f"{end[0]} R{end[1]}",
            }
            for n, pid, end in runs
            if n == top
        ],
        "rounds",
        "Counted across seasons; a round the player missed ends the run.",
    )


streaks = [
    streak_record("Nights won in a row", lambda p, k: podium_rank[k].get(p) == 1),
    streak_record("Podiums in a row", lambda p, k: p in podium_rank[k]),
    streak_record("Knockout rounds in a row", lambda p, k: p in semi_players[k]),
]
streaks = [s for s in streaks if s]

# -------------------------
# Seasons
# -------------------------

player_seasons = [
    {"season": season, **row}
    for season, data in standings.items()
    for row in data["standings"]
]

nights_won_in_season = []

for season, data in standings.items():
    counts = {}

    for rnd in data["rounds"]:
        counts[rnd["winner"]] = counts.get(rnd["winner"], 0) + 1

    nights_won_in_season += [
        {"season": season, "player_id": pid, "count": count}
        for pid, count in counts.items()
    ]

newest = max(standings)


def season_record(label, rows, key, unit=None, note=None):
    found = best(rows, key)

    if not found:
        return None

    value, top = found

    return record(
        label,
        value,
        [
            {
                "player_ids": [r["player_id"]],
                "season": int(r["season"]),
                "detail": "season in progress" if r["season"] == newest else None,
            }
            for r in top
        ],
        unit,
        note,
    )


finished = [c for c in all_time["champions"] if not c.get("in_progress")]
margins = [
    {"season": c["season"], "player_id": c["player_id"],
     "gap": c["total_points"] - c["runner_up_points"]}
    for c in finished
]

seasons = [
    season_record("Most points in a season", player_seasons,
                  lambda r: r["total_points"], "pts",
                  "Seasons have a different number of rounds."),
    season_record("Most nights won in a season", nights_won_in_season,
                  lambda r: r["count"]),
    season_record("Best leg difference in a season", player_seasons,
                  lambda r: r["leg_difference"]),
    season_record("Most matches won in a season", player_seasons,
                  lambda r: r["matches_won"], "wins"),
]

if margins:
    top = max(m["gap"] for m in margins)
    low = min(m["gap"] for m in margins)

    for label, value in (("Biggest title margin", top), ("Closest title race", low)):
        seasons.append(
            record(
                label,
                value,
                [
                    {"player_ids": [m["player_id"]], "season": int(m["season"])}
                    for m in margins if m["gap"] == value
                ],
                "pts",
                "Points between the champion and the runner-up.",
            )
        )

seasons = [s for s in seasons if s]

# -------------------------
# Rivalries (from head_to_head.json)
# -------------------------

h = head_to_head["highlights"]


def pair_holder(a, b, detail=None):
    return {"player_ids": [a, b], "versus": True, "detail": detail}


rivalries = []

mp = h["most_played"]
rivalries.append(
    record("Most played rivalry", mp["value"],
           [pair_holder(*p) for p in mp["pairs"]], "matches")
)

mk = h["most_knockout"]
rivalries.append(
    record("Most knockout meetings", mk["value"],
           [pair_holder(*p) for p in mk["pairs"]], "matches")
)

mf = h["most_finals"]
rivalries.append(
    record("Most finals against each other", mf["value"],
           [pair_holder(*p) for p in mf["pairs"]], "finals")
)

ml = h["most_legs"]
rivalries.append(
    record("Most legs played against each other", ml["value"],
           [pair_holder(*p) for p in ml["pairs"]], "legs")
)

gap = h["biggest_gap"]
rivalries.append(
    record(
        "Most one-sided rivalry",
        f"+{gap['margin']}",
        [pair_holder(e["player_id"], e["opponent_id"],
                     f"{e['wins']}–{e['losses']}") for e in gap["entries"]],
        None,
        "Biggest difference in wins.",
    )
)

ever = h["longest_streak_ever"]
rivalries.append(
    record(
        "Longest winning run against one player",
        ever["length"],
        [pair_holder(e["player_id"], e["opponent_id"]) for e in ever["entries"]],
        "wins",
    )
)

closest = h["closest"]
rivalries.append(
    record(
        "Closest rivalry",
        f"{closest['entries'][0]['a_wins']}–{closest['entries'][0]['b_wins']}"
        if closest["entries"] else "—",
        [pair_holder(e["player_id"], e["opponent_id"]) for e in closest["entries"]],
        None,
        "Wins level or one apart, most meetings.",
    )
)

semis = max(pair["semi"]["matches"] for pair in head_to_head["pairs"].values())
rivalries.append(
    record(
        "Most semi-final meetings",
        semis,
        [
            pair_holder(pair["a"], pair["b"])
            for pair in head_to_head["pairs"].values()
            if pair["semi"]["matches"] == semis
        ],
        "matches",
    )
)

ko_gap = max(
    abs(pair["knockout"]["a_wins"] - pair["knockout"]["b_wins"])
    for pair in head_to_head["pairs"].values()
)
rivalries.append(
    record(
        "Biggest knockout gap",
        f"+{ko_gap}",
        [
            pair_holder(
                pair["a"] if pair["knockout"]["a_wins"] > pair["knockout"]["b_wins"] else pair["b"],
                pair["b"] if pair["knockout"]["a_wins"] > pair["knockout"]["b_wins"] else pair["a"],
                f"{max(pair['knockout']['a_wins'], pair['knockout']['b_wins'])}–"
                f"{min(pair['knockout']['a_wins'], pair['knockout']['b_wins'])}",
            )
            for pair in head_to_head["pairs"].values()
            if abs(pair["knockout"]["a_wins"] - pair["knockout"]["b_wins"]) == ko_gap
        ],
    )
)

# -------------------------
# Career leaderboards (top 5, ties share a place)
# -------------------------

by_id = {row["player_id"]: row for row in all_time["standings"]}


def leaderboard(label, values, unit=None):
    """values: {player_id: number}. Only values above zero are listed."""
    ranked = sorted(
        ((pid, v) for pid, v in values.items() if v and v > 0),
        key=lambda x: (-x[1], x[0]),
    )

    rows, place = [], 0

    for index, (pid, value) in enumerate(ranked):
        if index == 0 or value != ranked[index - 1][1]:
            place = index + 1

        if place > TOP:
            break

        rows.append({"player_id": pid, "value": value, "place": place})

    out = {"label": label, "rows": rows}

    if unit:
        out["unit"] = unit

    return out


def entries_board(label, entries):
    """entries: [(player_id, value)]. Like leaderboard(), but a player may
    appear more than once (one row per entry)."""
    ranked = sorted(entries, key=lambda x: (-x[1], x[0]))

    rows, place = [], 0

    for index, (pid, value) in enumerate(ranked):
        if index == 0 or value != ranked[index - 1][1]:
            place = index + 1

        if place > TOP:
            break

        rows.append({"player_id": pid, "value": value, "place": place})

    return {"label": label, "rows": rows}


def count_for(field):
    return {pid: row[field] for pid, row in by_id.items()}


checkout_counts = {
    pid: sum(1 for e in p["bonuses"]["history"] if e["highestCheckout"])
    for pid, p in players.items()
}

# every single highest checkout of a round, one entry each: a player can
# appear several times (only the highest checkout of a round is noted in
# bonus_points.csv, so smaller checkouts are not in the data)
checkout_entries = [
    (pid, e["highestCheckout"])
    for pid, p in players.items()
    for e in p["bonuses"]["history"]
    if e["highestCheckout"]
]

podium_counts = {
    pid: p["podium"]["first"] + p["podium"]["second"] + p["podium"]["third"]
    for pid, p in players.items()
}

# three per row on the page: points and titles / progress through a night /
# matches / bonus skills
leaderboards = [
    leaderboard("Total points", count_for("total_points"), "pts"),
    leaderboard("Bonus points", count_for("bonus_points"), "pts"),
    leaderboard("Nights won", count_for("nights_won")),
    leaderboard("Podium finishes", podium_counts),
    leaderboard(
        "Reached knockout",
        {pid: p["knockoutRounds"]["reached"] for pid, p in players.items()},
    ),
    leaderboard("Finals played", count_for("finals")),
    leaderboard("Matches played", count_for("matches_played")),
    leaderboard("Matches won", count_for("matches_won")),
    leaderboard("Leg difference", count_for("leg_difference")),
    leaderboard("180s", {pid: p["bonuses"]["180s"] for pid, p in players.items()}),
    entries_board("Highest checkouts", checkout_entries),
    leaderboard("Rounds with the highest checkout", checkout_counts),
]

# every record card in a section explains itself (same wording rules
# everywhere: what is counted, and over which period)
NOTES = {
    "Most points in a night": "Placement points plus bonus points.",
    "Best leg difference in a night": "Legs won minus legs lost in one night.",
    "Most legs won in a night": "Across all matches of the night.",
    "Most matches won in a night": "Group and knockout matches together.",
    "Most matches in a round": "All matches of the round together.",
    "Hat tricks": "Won the night, hit a 180 and had the highest checkout.",
    "Perfect nights": "Nights with every match won.",
    "Biggest round": "Players taking part in one round.",
    "Most legs in a round": "All matches of the round together.",
    "Most 180s in a round": "Thrown by all players of the round.",
    "Highest checkout": "The highest checkout noted in any round.",
    "Nights won in a row": "Round wins, counted across seasons; a missed round ends the run.",
    "Podiums in a row": "Top-three finishes, counted across seasons; a missed round ends the run.",
    "Knockout rounds in a row": "Semi-final or later, counted across seasons; a missed round ends the run.",
    "Most nights won in a season": "Rounds won within one season.",
    "Most bonus points in a night": "From 180s and highest checkouts.",
    "Most matches won in a season": "Group and knockout matches together.",
    "Most semi-final meetings": "Semi-finals played against each other.",
    "Biggest knockout gap": "Difference in wins in semi-finals, bronze matches and finals.",
    "Best leg difference in a season": "Legs won minus legs lost in one season.",
    "Most played rivalry": "Matches against each other, all phases.",
    "Most knockout meetings": "Semi-finals, bronze matches and finals.",
    "Most finals against each other": "Meetings in a final.",
    "Most legs played against each other": "Legs in all their matches together.",
    "Longest winning run against one player": "Matches won in a row against the same player.",
}

for section in (night, streaks, seasons, rivalries):
    for item in section:
        item.setdefault("note", NOTES.get(item["label"]))

# -------------------------
# Chart data
# -------------------------

round_labels = [str(i + 1) for i in range(len(rounds))]  # 1 .. all rounds

# all-time points after every round (placement + bonus points)
totals = {}
cumulative = {}

for season, round_no, data in rounds:
    for row in data["results"]:
        pid = row["player_id"]
        totals[pid] = totals.get(pid, 0) + row["total_points"]

    for pid, value in totals.items():
        cumulative.setdefault(pid, {})[(season, round_no)] = value

top_players = [row["player_id"] for row in all_time["standings"][:5]]

race = [
    {"player_id": pid, "data": [0] * len(rounds)} for pid in top_players
]

# fill the rounds a player missed with the points they had before
for series in race:
    last = 0

    for index, (season, round_no, _) in enumerate(rounds):
        value = cumulative.get(series["player_id"], {}).get((season, round_no))

        if value is not None:
            last = value

        series["data"][index] = last

podium_chart = sorted(
    (
        {
            "player_id": pid,
            "first": p["podium"]["first"],
            "second": p["podium"]["second"],
            "third": p["podium"]["third"],
        }
        for pid, p in players.items()
    ),
    key=lambda r: (-(r["first"] + r["second"] + r["third"]), -r["first"], -r["second"]),
)
podium_chart = [r for r in podium_chart if r["first"] + r["second"] + r["third"] > 0]

charts = {
    "labels": round_labels,
    "round_dates": [
        f"{season} · Round {round_no}" for season, round_no, _ in rounds
    ],
    "race": race,
    "podium": podium_chart,
    "players": [d["info"]["number_of_players"] for _, _, d in rounds],
    "highest_checkout": [d["info"]["highest_checkout"] for _, _, d in rounds],
    "highest_checkout_by": [d["info"]["highest_checkout_by"] for _, _, d in rounds],
    "oneeighties": [d["info"]["180s"] for _, _, d in rounds],
    "oneeighties_by": [d["info"]["180s_by"] for _, _, d in rounds],
}

records = {
    "night": night,
    "streaks": streaks,
    "seasons": seasons,
    "rivalries": rivalries,
    "leaderboards": leaderboards,
    "charts": charts,
}

with open(OUTPUT_FILES["records"], "w", encoding="utf-8") as f:
    json.dump(records, f, indent=2, ensure_ascii=False)

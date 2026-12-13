# -------------------------
# Imports
# -------------------------

import pandas as pd
import json
from pathlib import Path

from utils import (
    MATCHES_FILE,
    BONUS_FILE,
    OUTPUT_FILES,
    prepare_data,
    bonus_points_for,
    calculate_season_progression,
    calculate_season_standings,
)

# ============================================================
# Load data
# ============================================================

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

# ============================================================
# Helper functions
# ============================================================

def percentage(value, total):
    if total == 0:
        return None

    return round(value / total * 100, 2)


def average(values):
    if not values:
        return None

    return round(sum(values) / len(values), 2)


def result(player_score, opponent_score):
    if player_score > opponent_score:
        return "W"

    if player_score < opponent_score:
        return "L"

    return "D"


def get_player_matches(player_id):
    """
    Returns all matches involving the player.

    The returned dataframe always contains:

        player_score
        opponent_score
        opponent_id

    regardless of whether the player was player1 or player2.
    """

    player1_matches = matches[
        matches["player1_id"] == player_id
    ].copy()

    player1_matches["player_score"] = (
        player1_matches["player1_score"]
    )

    player1_matches["opponent_score"] = (
        player1_matches["player2_score"]
    )

    player1_matches["opponent_id"] = (
        player1_matches["player2_id"]
    )

    player2_matches = matches[
        matches["player2_id"] == player_id
    ].copy()

    player2_matches["player_score"] = (
        player2_matches["player2_score"]
    )

    player2_matches["opponent_score"] = (
        player2_matches["player1_score"]
    )

    player2_matches["opponent_id"] = (
        player2_matches["player1_id"]
    )

    player_matches = pd.concat(
        [
            player1_matches,
            player2_matches
        ]
    )

    # matches.csv is in the order the matches were played
    # (by date, inside a round: group, semi, bronze, final), so
    # sorting by the original row number keeps that order.
    return (
        player_matches
        .sort_index()
        .reset_index(drop=True)
    )


def current_streak(results):
    """
    Current run of identical results at the end of a list of
    "W" / "L" results, e.g. ["L", "W", "W"] -> {"type": "W", "length": 2}.
    """

    if not results or results[-1] == "D":
        return None

    length = 0

    for outcome in reversed(results):
        if outcome != results[-1]:
            break

        length += 1

    return {
        "type": results[-1],
        "length": length,
    }


def calculate_streaks(results):
    """
    Calculate current and longest winning/losing streaks.
    """

    longest_winning = 0
    longest_losing = 0

    current_type = None
    current_length = 0

    for r in results:

        if r == current_type:
            current_length += 1
        else:
            current_type = r
            current_length = 1

        if r == "W":
            longest_winning = max(
                longest_winning,
                current_length
            )

        elif r == "L":
            longest_losing = max(
                longest_losing,
                current_length
            )

    current_type = None
    current_length = 0

    if results:

        current_type = results[-1]
        current_length = 1

        for i in range(len(results) - 2, -1, -1):

            if results[i] == current_type:
                current_length += 1
            else:
                break

    return {
        "current": current_length,
        "currentType": current_type,
        "longestWinning": longest_winning,
        "longestLosing": longest_losing,
    }


def calculate_phase_stats(
    player_matches,
    phase
):
    """
    Calculate match and leg statistics for a phase.
    """

    # `phase` can be one phase or a list of phases
    phase_names = (
        [phase] if isinstance(phase, str) else list(phase)
    )

    phase_matches = player_matches[
        player_matches["phase"].str.lower().isin(
            [name.lower() for name in phase_names]
        )
    ]

    matches_played = len(phase_matches)

    matches_won = int(
        (
            phase_matches["player_score"]
            > phase_matches["opponent_score"]
        ).sum()
    )

    matches_lost = int(
        (
            phase_matches["player_score"]
            < phase_matches["opponent_score"]
        ).sum()
    )

    legs_won = int(
        phase_matches["player_score"].sum()
    )

    legs_lost = int(
        phase_matches["opponent_score"].sum()
    )

    legs_played = (
        legs_won
        + legs_lost
    )

    return {
        "matches": {
            "played": matches_played,
            "won": matches_won,
            "lost": matches_lost,
            "winRate": percentage(
                matches_won,
                matches_played
            ),
        },

        "legs": {
            "played": legs_played,
            "won": legs_won,
            "lost": legs_lost,
            "winRate": percentage(
                legs_won,
                legs_played
            ),
        },
    }


# ============================================================
# Find all players
# ============================================================

player_ids = set(
    matches["player1_id"]
)

player_ids.update(
    matches["player2_id"]
)

player_ids.update(
    bonus_points["player_id"]
)


# ============================================================
# Standings (same calculation as standings.json)
# ============================================================

# progression[season][player_id][round] -> the player's row for
# that round: round result + season table after the round
progression = {}

# season_tables[season] -> final season table, indexed by player_id
season_tables = {}

for season in sorted(matches["season"].unique()):

    season = int(season)

    progression[season] = {}

    for row in calculate_season_progression(
        season, matches, bonus_points
    ):
        progression[season].setdefault(
            row["player_id"], {}
        )[row["round"]] = row

    season_tables[season] = (
        calculate_season_standings(
            season, matches, bonus_points
        )
        .set_index("player_id")
    )

current_season = max(season_tables)
current_table = season_tables[current_season]

# ============================================================
# Generate statistics
# ============================================================

players = {}


for player_id in sorted(player_ids):

    player_matches = get_player_matches(
        player_id
    )

    # --------------------------------------------------------
    # Basic match information
    # --------------------------------------------------------

    match_results = [
        result(
            row.player_score,
            row.opponent_score
        )
        for row in player_matches.itertuples()
    ]

    matches_played = len(
        player_matches
    )

    matches_won = match_results.count("W")
    matches_lost = match_results.count("L")

    # --------------------------------------------------------
    # Leg statistics
    # --------------------------------------------------------

    legs_won = int(
        player_matches["player_score"].sum()
    )

    legs_lost = int(
        player_matches["opponent_score"].sum()
    )

    legs_played = (
        legs_won
        + legs_lost
    )

    # --------------------------------------------------------
    # Whitewashes
    #
    # Won the match without losing a leg.
    # --------------------------------------------------------

    whitewashes = int(
        (
            (player_matches["player_score"]
             > player_matches["opponent_score"])
            &
            (player_matches["opponent_score"] == 0)
        ).sum()
    )

    # --------------------------------------------------------
    # Shutouts
    #
    # Lost the match without winning a leg.
    # --------------------------------------------------------

    shutouts = int(
        (
            (player_matches["player_score"]
             < player_matches["opponent_score"])
            &
            (player_matches["player_score"] == 0)
        ).sum()
    )

    # --------------------------------------------------------
    # Streaks
    # --------------------------------------------------------

    streaks = calculate_streaks(
        match_results
    )

    # --------------------------------------------------------
    # Last 10 form
    # --------------------------------------------------------

    last10 = match_results[-10:]

    # --------------------------------------------------------
    # Phase statistics
    # --------------------------------------------------------

    phases = {}

    available_phases = (
        player_matches["phase"]
        .dropna()
        .unique()
    )

    for phase in sorted(available_phases):

        phases[phase] = calculate_phase_stats(
            player_matches,
            phase
        )

    # All knockout matches together (semi, bronze, final)
    phases["knockout"] = calculate_phase_stats(
        player_matches,
        ["semi", "bronze", "final"]
    )

    # --------------------------------------------------------
    # Season statistics
    #
    # These do NOT depend on the standings system.
    # --------------------------------------------------------

    seasons = {}

    for season, season_matches in (
        player_matches.groupby("season")
    ):

        season_results = [
            result(
                row.player_score,
                row.opponent_score
            )
            for row in season_matches.itertuples()
        ]

        season_wins = (
            season_results.count("W")
        )

        season_losses = (
            season_results.count("L")
        )

        season_legs_won = int(
            season_matches["player_score"].sum()
        )

        season_legs_lost = int(
            season_matches["opponent_score"].sum()
        )

        season_table = season_tables[int(season)]
        in_table = player_id in season_table.index

        season_standing = (
            int(season_table.loc[player_id, "#"])
            if in_table else None
        )
        season_points = (
            int(season_table.loc[player_id, "total_points"])
            if in_table else None
        )
        season_bonus_points = (
            int(season_table.loc[player_id, "bonus_points"])
            if in_table else None
        )
        season_nights_won = (
            int(season_table.loc[player_id, "nights_won"])
            if in_table else None
        )

        seasons[str(int(season))] = {

            "matches": {
                "played": len(season_matches),
                "won": season_wins,
                "lost": season_losses,
                "winRate": percentage(
                    season_wins,
                    len(season_matches)
                ),
            },

            "legs": {
                "played": (
                    season_legs_won
                    + season_legs_lost
                ),
                "won": season_legs_won,
                "lost": season_legs_lost,
                "winRate": percentage(
                    season_legs_won,
                    season_legs_won
                    + season_legs_lost
                ),
            },

            "roundsPlayed": int(
                season_matches["round"]
                .nunique()
            ),

            # Final position in the season table
            "standing": season_standing,

            # Total points (incl. bonus) in the season
            "points": season_points,

            "bonusPoints": season_bonus_points,

            "nightsWon": season_nights_won,
        }

    # --------------------------------------------------------
    # Round statistics
    #
    # These are statistics about the matches in a round.
    # They do NOT assume anything about how a "night"
    # or round standing is calculated.
    # --------------------------------------------------------

    round_results = []

    grouped_rounds = player_matches.groupby(
        ["season", "round"]
    )

    for (
        season,
        round_number
    ), round_matches in grouped_rounds:

        round_wins = int(
            (
                round_matches["player_score"]
                >
                round_matches["opponent_score"]
            ).sum()
        )

        round_losses = int(
            (
                round_matches["player_score"]
                <
                round_matches["opponent_score"]
            ).sum()
        )

        round_legs_won = int(
            round_matches["player_score"].sum()
        )

        round_legs_lost = int(
            round_matches["opponent_score"].sum()
        )

        round_row = progression[int(season)][player_id][
            int(round_number)
        ]

        round_results.append({

            "season": int(season),

            "round": int(round_number),

            "matches": len(round_matches),

            "wins": round_wins,

            "losses": round_losses,

            "winRate": percentage(
                round_wins,
                len(round_matches)
            ),

            "legsWon": round_legs_won,

            "legsLost": round_legs_lost,

            "legWinRate": percentage(
                round_legs_won,
                round_legs_won
                + round_legs_lost
            ),

            # Position in this round (1 = night winner)
            "standing": round_row["round_position"],

            # Points earned in this round (incl. bonus)
            "points": round_row["round_total_points"],

            "roundPoints": round_row["round_points"],

            "bonusPoints": round_row["round_bonus_points"],

            # Season table after this round
            "seasonStanding": round_row["position"],

            "seasonPoints": round_row["total_points"],

            "positionChange": round_row["position_change"],
        })

    round_results.sort(
        key=lambda x: (
            x["season"],
            x["round"]
        )
    )

    # --------------------------------------------------------
    # Last 10 rounds
    # --------------------------------------------------------

    last10_rounds = sorted(
        round_results,
        key=lambda x: (
            x["season"],
            x["round"]
        ),
        reverse=True
    )[:10]

    # --------------------------------------------------------
    # Bonus points
    #
    # Rules:
    #
    # - Highest checkout in a round = 1 point
    # - 170 checkout = 2 points
    # - Each 180 = 2 points
    #
    # bonus_points.csv already contains only the
    # highest checkout(s) and 180s for each round.
    # --------------------------------------------------------

    player_bonuses = bonus_points[
        bonus_points["player_id"]
        == player_id
    ].sort_values(
        ["season", "round"]
    )

    bonus_history = []

    total_bonus_points = 0
    career_180s = 0
    highest_checkout = None

    # Process each round separately
    for (
        season,
        round_number
    ), round_bonuses in player_bonuses.groupby(
        ["season", "round"]
    ):

        round_bonus_points = 0
        round_180s = 0
        round_checkout = None
        round_checkout_points = 0
        round_180_points = 0

        for row in round_bonuses.itertuples():

            bonus = int(row.bonus)

            # 180
            if bonus == 180:

                round_180s += 1
                round_180_points += 2
                round_bonus_points += 2

            # Checkout
            else:

                # See bonus_points_for() in utils.py
                checkout_points = bonus_points_for(bonus)

                round_checkout_points += checkout_points
                round_bonus_points += checkout_points

                if (
                    round_checkout is None
                    or bonus > round_checkout
                ):
                    round_checkout = bonus

                if (
                    highest_checkout is None
                    or bonus > highest_checkout
                ):
                    highest_checkout = bonus

        total_bonus_points += round_bonus_points
        career_180s += round_180s

        bonus_history.append({

            "season": int(season),

            "round": int(round_number),

            "highestCheckout": round_checkout,

            "180s": round_180s,

            "checkoutPoints": round_checkout_points,

            "oneEightyPoints": round_180_points,

            "total": round_bonus_points,
        })

    # Number of bonus events in the CSV
    bonus_events = len(
        player_bonuses
    )

    # --------------------------------------------------------
    # Head-to-head
    # --------------------------------------------------------

    head_to_head = {}

    for (
        opponent_id,
        opponent_matches
    ) in player_matches.groupby(
        "opponent_id"
    ):

        opponent_wins = int(
            (
                opponent_matches["player_score"]
                >
                opponent_matches["opponent_score"]
            ).sum()
        )

        opponent_losses = int(
            (
                opponent_matches["player_score"]
                <
                opponent_matches["opponent_score"]
            ).sum()
        )

        opponent_legs_won = int(
            opponent_matches["player_score"].sum()
        )

        opponent_legs_lost = int(
            opponent_matches["opponent_score"].sum()
        )

        head_to_head[opponent_id] = {

            "matches": len(
                opponent_matches
            ),

            # Current win/loss streak against this opponent. The
            # matches are in the order they were played, so a group
            # match and a semi/final in the same round count in order.
            "streak": current_streak([
                result(row.player_score, row.opponent_score)
                for row in opponent_matches.itertuples()
            ]),

            "wins": opponent_wins,

            "losses": opponent_losses,

            "winRate": percentage(
                opponent_wins,
                len(opponent_matches)
            ),

            "legsWon": opponent_legs_won,

            "legsLost": opponent_legs_lost,

            "legWinRate": percentage(
                opponent_legs_won,
                opponent_legs_won
                + opponent_legs_lost
            ),
        }

    # --------------------------------------------------------
    # Dominating opponent
    # --------------------------------------------------------

    dominating = None

    if head_to_head:

        dominating_id = max(
            head_to_head,
            key=lambda opponent:
                head_to_head[opponent]["wins"]
        )

        dominating_wins = (
            head_to_head[dominating_id]["wins"]
        )

        if dominating_wins > 0:

            dominating = {

                "playerId": dominating_id,

                "matchesWon":
                    dominating_wins,
            }

    # --------------------------------------------------------
    # Archenemy
    # --------------------------------------------------------

    archenemy = None

    if head_to_head:

        archenemy_id = max(
            head_to_head,
            key=lambda opponent:
                head_to_head[opponent]["losses"]
        )

        archenemy_losses = (
            head_to_head[archenemy_id]["losses"]
        )

        if archenemy_losses > 0:

            archenemy = {

                "playerId": archenemy_id,

                "matchesLost":
                    archenemy_losses,
            }

    # --------------------------------------------------------
    # Match history
    # --------------------------------------------------------

    match_history = []

    for row in player_matches.itertuples():

        match_history.append({

            "date": row.date.strftime(
                "%Y-%m-%d"
            ),

            "season": int(row.season),

            "round": int(row.round),

            "phase": row.phase,

            "opponentId": row.opponent_id,

            "score": int(
                row.player_score
            ),

            "opponentScore": int(
                row.opponent_score
            ),

            "result": result(
                row.player_score,
                row.opponent_score
            ),
        })

    # --------------------------------------------------------
    # Standing-based statistics
    # --------------------------------------------------------

    round_standings = [
        r["standing"] for r in round_results
    ]

    night_wins = [
        r for r in round_results if r["standing"] == 1
    ]

    best_round = (
        min(round_results, key=lambda r: (r["standing"], -r["points"]))
        if round_results else None
    )
    worst_round = (
        max(round_results, key=lambda r: (r["standing"], -r["points"]))
        if round_results else None
    )

    def round_ref(r):
        return (
            None if r is None else {
                "season": r["season"],
                "round": r["round"],
                "standing": r["standing"],
                "points": r["points"],
            }
        )

    season_standings_list = [
        {"season": int(k), "standing": v["standing"], "points": v["points"]}
        for k, v in seasons.items()
    ]

    current = None
    chasing = None
    chased_by = None
    gap_to_leader = None

    if player_id in current_table.index:

        position = int(current_table.loc[player_id, "#"])
        points = int(current_table.loc[player_id, "total_points"])

        current = {
            "season": int(current_season),
            "standing": position,
            "points": points,
        }

        gap_to_leader = int(
            current_table["total_points"].max() - points
        )

        def table_neighbour(pos):
            row = current_table[current_table["#"] == pos]
            if row.empty:
                return None
            return {
                "playerId": row.index[0],
                "standing": pos,
                "points": int(row["total_points"].iloc[0]),
                "pointDifference": abs(
                    int(row["total_points"].iloc[0]) - points
                ),
            }

        # player directly above / below in the current table
        chasing = table_neighbour(position - 1)
        chased_by = table_neighbour(position + 1)

    # --------------------------------------------------------
    # Round form: result of the last 10 rounds + trend
    #
    # Trend compares the average round position of the more
    # recent half with the earlier half (lower position is
    # better): up / flat / down. A change of less than half a
    # position counts as flat. Needs at least 4 rounds.
    # --------------------------------------------------------

    last_rounds_form = [
        {
            "season": r["season"],
            "round": r["round"],
            "standing": r["standing"],
            "points": r["points"],
        }
        for r in round_results[-10:]
    ]

    form_trend = None

    if len(last_rounds_form) >= 4:

        half = len(last_rounds_form) // 2

        earlier_avg = average(
            [r["standing"] for r in last_rounds_form[:-half]]
        )
        recent_avg = average(
            [r["standing"] for r in last_rounds_form[-half:]]
        )

        change = earlier_avg - recent_avg  # > 0: moved up

        form_trend = {
            "direction": (
                "up" if change >= 0.5
                else "down" if change <= -0.5
                else "flat"
            ),
            "earlierAverage": earlier_avg,
            "recentAverage": recent_avg,
        }

    # --------------------------------------------------------
    # Podium finishes (position in the round)
    # --------------------------------------------------------

    podium = {
        "first": sum(r["standing"] == 1 for r in round_results),
        "second": sum(r["standing"] == 2 for r in round_results),
        "third": sum(r["standing"] == 3 for r in round_results),
        "nights": len(round_results),
    }

    average_points = average(
        [r["points"] for r in round_results]
    )

    # --------------------------------------------------------
    # How far the player got in each round (from the matches)
    # --------------------------------------------------------

    knockout_reached = semi_exits = runner_up = won_final = 0

    for _, night_matches in player_matches.groupby(
        ["season", "round"]
    ):
        phases_played = set(night_matches["phase"].str.lower())

        if not phases_played & {"semi", "bronze", "final"}:
            continue

        knockout_reached += 1

        def lost(phase):
            row = night_matches[
                night_matches["phase"].str.lower() == phase
            ]
            return bool(
                (row["player_score"] < row["opponent_score"]).any()
            )

        if "final" in phases_played:
            if lost("final"):
                runner_up += 1
            else:
                won_final += 1
        elif lost("semi"):
            semi_exits += 1

    knockout_rounds = {
        "nights": len(round_results),
        "reached": knockout_reached,
        "lostInSemi": semi_exits,
        "runnerUp": runner_up,
        "won": won_final,
    }

    # --------------------------------------------------------
    # Build final player object
    # --------------------------------------------------------

    players[player_id] = {

        "playerId": player_id,

        # ====================================================
        # Overview
        # ====================================================

        "overview": {

            "matchesPlayed": matches_played,

            "matchesWon": matches_won,

            "matchesLost": matches_lost,

            "winRate": percentage(
                matches_won,
                matches_played
            ),

            "legsPlayed": legs_played,

            "legsWon": legs_won,

            "legsLost": legs_lost,

            "legWinRate": percentage(
                legs_won,
                legs_played
            ),

            "seasonsPlayed": int(
                player_matches["season"]
                .nunique()
            ),

            "roundsPlayed": int(
                player_matches[
                    ["season", "round"]
                ]
                .drop_duplicates()
                .shape[0]
            ),
        },

        # ====================================================
        # Phases
        # ====================================================

        "phases": phases,

        # 1st / 2nd / 3rd places and rounds played
        "podium": podium,

        # How far the player got in the rounds played
        "knockoutRounds": knockout_rounds,

        # ====================================================
        # Seasons
        # ====================================================

        "seasons": seasons,

        # ====================================================
        # Rounds
        # ====================================================

        "rounds": {

            "played": len(
                round_results
            ),

            "all": round_results,

            "last10": last10_rounds,

            # Average position over the rounds played
            "averageStanding": average(round_standings),

            # Average points (incl. bonus) per round
            "averagePoints": average_points,

            # Best / worst round (by position, then points)
            "best": round_ref(best_round),

            "worst": round_ref(worst_round),
        },

        # ====================================================
        # Form
        # ====================================================

        "form": {

            # Result of the last 10 rounds, oldest first
            "lastRounds": last_rounds_form,

            "averageStanding": average(
                [r["standing"] for r in last_rounds_form]
            ),

            "trend": form_trend,

            # Match based form (last 10 matches)
            "last10": last10,

            "last10WinRate": percentage(
                last10.count("W"),
                len(last10)
            ),

            "streaks": streaks,
        },

        # ====================================================
        # Bonuses
        # ====================================================

        "bonuses": {

            "total": total_bonus_points,

            "events": bonus_events,

            "180s": career_180s,

            "highestCheckout":
                highest_checkout,

            "history": bonus_history,
        },

        # ====================================================
        # Head-to-head
        # ====================================================

        "headToHead": head_to_head,

        # ====================================================
        # Rivals
        # ====================================================

        "rivals": {

            "dominating": dominating,

            "archenemy": archenemy,
        },

        # ====================================================
        # Whitewashes
        # ====================================================

        "whitewashes": {

            "count": whitewashes,

            "percentage": percentage(
                whitewashes,
                matches_played
            ),
        },

        # ====================================================
        # Shutouts
        # ====================================================

        "shutouts": {

            "count": shutouts,

            "percentage": percentage(
                shutouts,
                matches_played
            ),
        },

        # ====================================================
        # Standing-related statistics
        #
        # current: position in the table of the latest season
        # chasing: the player directly above, chasedBy: below
        # ====================================================

        "standing": {

            "current": current,

            "currentPoints": (
                current["points"] if current else None
            ),

            "bestSeason": (
                min(season_standings_list,
                    key=lambda x: (x["standing"], -x["points"]))
                if season_standings_list else None
            ),

            "worstSeason": (
                max(season_standings_list,
                    key=lambda x: (x["standing"], -x["points"]))
                if season_standings_list else None
            ),

            "chasing": chasing,

            "chasedBy": chased_by,

            "gapToLeader": gap_to_leader,

            "firstNightWon": round_ref(
                night_wins[0] if night_wins else None
            ),

            "lastNightWon": round_ref(
                night_wins[-1] if night_wins else None
            ),

            "nightsWon": len(night_wins),
        },

        # ====================================================
        # Match history
        # ====================================================

        "matches": match_history,
    }


# -------------------------
# Save results
# -------------------------

with open(
    OUTPUT_FILES["players"],
    "w",
    encoding="utf-8"
) as f:
    json.dump(
        players,
        f,
        indent=2,
        ensure_ascii=False,
    )

print("Players generated successfully.")


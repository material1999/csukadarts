from pathlib import Path

import pandas as pd


# Paths are resolved from this file, so the scripts work
# no matter which directory they are started from.
ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "public" / "results"
GENERATED_DIR = RESULTS_DIR / "generated"

MATCHES_FILE = RESULTS_DIR / "matches.csv"
BONUS_FILE = RESULTS_DIR / "bonus_points.csv"
# Only written by the tournament app, when the ranking rules can't
# separate players and the order was decided at the board.
TIEBREAK_FILE = RESULTS_DIR / "tiebreaks.csv"

OUTPUT_FILES = {
    "home": GENERATED_DIR / "home.json",
    "standings": GENERATED_DIR / "standings.json",
    "all_time": GENERATED_DIR / "all_time.json",
    "head_to_head": GENERATED_DIR / "head_to_head.json",
    "results": GENERATED_DIR / "results.json",
    "players": GENERATED_DIR / "players.json",
    "records": GENERATED_DIR / "records.json",
}


def bonus_points_for(bonus):
    """
    Points for one row of bonus_points.csv.

    180            -> 2 points
    170 checkout   -> 2 points
    other checkout -> 1 point (highest checkout of the round)
    """
    bonus = int(bonus)

    if bonus == 180 or bonus == 170:
        return 2

    return 1


def prepare_data(matches, bonus_points):

    # -------------------------
    # Matches
    # -------------------------
    matches["date"] = pd.to_datetime(
        matches[["year", "month", "day"]]
    )

    matches["season"] = matches["year"].astype(int)
    matches["round"] = matches["round"].astype(int)
    matches["player1_score"] = matches["player1_score"].astype(int)
    matches["player2_score"] = matches["player2_score"].astype(int)
    matches["phase"] = matches["phase"].astype(str)

    matches = matches[
        [
            "date",
            "season",
            "round",
            "phase",
            "player1_id",
            "player1_score",
            "player2_id",
            "player2_score",
        ]
    ]

    # -------------------------
    # Bonus Points
    # -------------------------
    bonus_points["season"] = bonus_points["season"].astype(int)
    bonus_points["round"] = bonus_points["round"].astype(int)
    bonus_points["bonus"] = bonus_points["bonus"].astype(int)
    bonus_points["player_id"] = bonus_points["player_id"].astype(str)

    round_dates = (
        matches
        .drop_duplicates(["season", "round"])
        .set_index(["season", "round"])["date"]
    )

    bonus_points["date"] = bonus_points.set_index(
        ["season", "round"]
    ).index.map(round_dates)

    bonus_points = bonus_points[
        [
            "date",
            "season",
            "round",
            "player_id",
            "bonus",
        ]
    ]

    return matches, bonus_points


def load_tiebreaks(season, round):
    """{player_id: rank} decided by hand for one round."""
    if not TIEBREAK_FILE.exists():
        return {}

    rows = pd.read_csv(TIEBREAK_FILE, sep=";")
    rows = rows[(rows["season"] == season) & (rows["round"] == round)]

    return dict(zip(rows["player_id"], rows["rank"]))


def calculate_round_group(season, round, matches, tiebreaks=None):

    if tiebreaks is None:
        tiebreaks = load_tiebreaks(season, round)

    group_matches = matches[
        (matches["season"] == season) &
        (matches["round"] == round) &
        (matches["phase"] == "group")
    ].copy()

    # sorted, so that a full tie is ordered the same way on every run
    players = sorted(
        set(group_matches["player1_id"]) |
        set(group_matches["player2_id"])
    )

    results = {
        player: {
            "player_id": player,
            "matches_played": 0,
            "matches_won": 0,
            "matches_lost": 0,
            "legs_played": 0,
            "legs_won": 0,
            "legs_lost": 0,
        }
        for player in players
    }

    # Calculate match results
    for _, match in group_matches.iterrows():

        p1 = match["player1_id"]
        p2 = match["player2_id"]
        s1 = match["player1_score"]
        s2 = match["player2_score"]

        results[p1]["matches_played"] += 1
        results[p2]["matches_played"] += 1

        results[p1]["legs_played"] += s1 + s2
        results[p2]["legs_played"] += s1 + s2

        results[p1]["legs_won"] += s1
        results[p1]["legs_lost"] += s2

        results[p2]["legs_won"] += s2
        results[p2]["legs_lost"] += s1

        if s1 > s2:
            results[p1]["matches_won"] += 1
            results[p2]["matches_lost"] += 1

        elif s2 > s1:
            results[p2]["matches_won"] += 1
            results[p1]["matches_lost"] += 1

    standings = pd.DataFrame(results.values())

    standings["leg_difference"] = (
        standings["legs_won"] - standings["legs_lost"]
    )

    # Initial sorting
    standings = standings.sort_values(
        ["matches_won", "leg_difference", "legs_won"],
        ascending=[False, False, False]
    ).reset_index(drop=True)

    # Find groups tied on all three criteria
    tied_columns = [
        "matches_won",
        "leg_difference",
        "legs_won",
    ]

    final_groups = []

    for _, tied_group in standings.groupby(
        tied_columns,
        sort=False
    ):

        # No tie
        if len(tied_group) == 1:
            final_groups.append(tied_group)
            continue

        tied_players = tied_group["player_id"].tolist()

        # Only matches between tied players
        h2h_matches = group_matches[
            group_matches["player1_id"].isin(tied_players) &
            group_matches["player2_id"].isin(tied_players)
        ]

        # Calculate H2H wins and leg difference
        h2h = {
            player: {
                "matches_won": 0,
                "leg_difference": 0,
            }
            for player in tied_players
        }

        for _, match in h2h_matches.iterrows():

            p1 = match["player1_id"]
            p2 = match["player2_id"]
            s1 = match["player1_score"]
            s2 = match["player2_score"]

            # Leg difference
            h2h[p1]["leg_difference"] += s1 - s2
            h2h[p2]["leg_difference"] += s2 - s1

            # Match winner
            if s1 > s2:
                h2h[p1]["matches_won"] += 1

            elif s2 > s1:
                h2h[p2]["matches_won"] += 1

        # Add H2H criteria
        tied_group = tied_group.copy()

        tied_group["h2h_matches_won"] = tied_group["player_id"].map(
            lambda p: h2h[p]["matches_won"]
        )

        tied_group["h2h_leg_difference"] = tied_group["player_id"].map(
            lambda p: h2h[p]["leg_difference"]
        )

        # H2H order
        # Manual order, used only when everything else is level
        tied_group["tiebreak"] = tied_group["player_id"].map(
            lambda p: tiebreaks.get(p, 0)
        )

        tied_group = tied_group.sort_values(
            [
                "h2h_matches_won",
                "h2h_leg_difference",
                "tiebreak",
            ],
            ascending=[False, False, True]
        )

        final_groups.append(tied_group)

    standings = pd.concat(
        final_groups,
        ignore_index=True
    )

    # Remove temporary H2H columns
    standings = standings.drop(
        columns=[
            "h2h_matches_won",
            "h2h_leg_difference",
            "tiebreak",
        ],
        errors="ignore"
    )

    # Add position
    standings["#"] = range(1, len(standings) + 1)

    standings = standings[
        [
            "#",
            "player_id",
            "matches_played",
            "matches_won",
            "matches_lost",
            "legs_played",
            "legs_won",
            "legs_lost",
            "leg_difference",
        ]
    ]

    return standings


def calculate_round_results(season, round, matches, bonus_points,
                            tiebreaks=None):

    # -------------------------
    # Group standings
    # -------------------------
    group_standings = calculate_round_group(season, round, matches, tiebreaks)

    # Start with group statistics
    results = group_standings.copy()

    # -------------------------
    # Knockout matches
    # -------------------------
    knockout_matches = matches[
        (matches["season"] == season) &
        (matches["round"] == round) &
        (matches["phase"].isin(["semi", "final"]))
    ].copy()

    semi_matches = knockout_matches[
        knockout_matches["phase"] == "semi"
    ]

    final_matches = knockout_matches[
        knockout_matches["phase"] == "final"
    ]

    # -------------------------
    # Determine semifinal results
    # -------------------------
    semi_winners = []
    semi_losers = []

    for _, match in semi_matches.iterrows():

        if match["player1_score"] > match["player2_score"]:
            winner = match["player1_id"]
            loser = match["player2_id"]
        else:
            winner = match["player2_id"]
            loser = match["player1_id"]

        semi_winners.append(winner)
        semi_losers.append(loser)

    # -------------------------
    # Determine final results
    # -------------------------
    winner = None
    second_place = None

    if len(final_matches) > 0:

        final_match = final_matches.iloc[0]

        if final_match["player1_score"] > final_match["player2_score"]:
            winner = final_match["player1_id"]
            second_place = final_match["player2_id"]
        else:
            winner = final_match["player2_id"]
            second_place = final_match["player1_id"]

    # -------------------------
    # Determine bronze / 3rd place
    # -------------------------
    bronze_matches = matches[
        (matches["season"] == season) &
        (matches["round"] == round) &
        (matches["phase"] == "bronze")
    ].copy()

    third_place = None
    fourth_place = None

    if len(bronze_matches) > 0:

        bronze_match = bronze_matches.iloc[0]

        if bronze_match["player1_score"] > bronze_match["player2_score"]:
            third_place = bronze_match["player1_id"]
            fourth_place = bronze_match["player2_id"]
        else:
            third_place = bronze_match["player2_id"]
            fourth_place = bronze_match["player1_id"]

    else:

        # No bronze match:
        # use group standings to determine 3rd/4th
        # among the two semifinal losers

        semi_losers_df = results[
            results["player_id"].isin(semi_losers)
        ].copy()

        semi_losers_df = semi_losers_df.sort_values(
            [
                "matches_won",
                "leg_difference",
                "legs_won",
            ],
            ascending=[False, False, False]
        )

        third_place = semi_losers_df.iloc[0]["player_id"]
        fourth_place = semi_losers_df.iloc[1]["player_id"]

    # -------------------------
    # Add knockout statistics
    # -------------------------
    knockout_all = matches[
        (matches["season"] == season) &
        (matches["round"] == round) &
        (matches["phase"].isin(["semi", "final", "bronze"]))
    ].copy()

    for _, match in knockout_all.iterrows():

        p1 = match["player1_id"]
        p2 = match["player2_id"]
        s1 = match["player1_score"]
        s2 = match["player2_score"]

        # Matches played
        results.loc[
            results["player_id"] == p1,
            "matches_played"
        ] += 1

        results.loc[
            results["player_id"] == p2,
            "matches_played"
        ] += 1

        # Legs played
        results.loc[
            results["player_id"] == p1,
            "legs_played"
        ] += s1 + s2

        results.loc[
            results["player_id"] == p2,
            "legs_played"
        ] += s1 + s2

        # Legs won / lost
        results.loc[
            results["player_id"] == p1,
            "legs_won"
        ] += s1

        results.loc[
            results["player_id"] == p1,
            "legs_lost"
        ] += s2

        results.loc[
            results["player_id"] == p2,
            "legs_won"
        ] += s2

        results.loc[
            results["player_id"] == p2,
            "legs_lost"
        ] += s1

        # Match result
        if s1 > s2:

            results.loc[
                results["player_id"] == p1,
                "matches_won"
            ] += 1

            results.loc[
                results["player_id"] == p2,
                "matches_lost"
            ] += 1

        elif s2 > s1:

            results.loc[
                results["player_id"] == p2,
                "matches_won"
            ] += 1

            results.loc[
                results["player_id"] == p1,
                "matches_lost"
            ] += 1

    # -------------------------
    # Recalculate leg difference
    # -------------------------
    results["leg_difference"] = (
        results["legs_won"] - results["legs_lost"]
    )

    # -------------------------
    # Assign final positions
    # -------------------------

    # calculate_round_group() already returns players
    # in group-standing order.
    results = results.reset_index(drop=True)

    # Store original group position
    results["group_position"] = range(
        1,
        len(results) + 1
    )

    # Assign positions to knockout players
    positions = {
        winner: 1,
        second_place: 2,
        third_place: 3,
        fourth_place: 4,
    }

    results["#"] = results["player_id"].map(positions)

    # Everyone without a knockout position keeps
    # their original group position.
    results["#"] = results["#"].fillna(
        results["group_position"]
    )

    results["#"] = results["#"].astype(int)

    # Remove temporary column
    results = results.drop(
        columns=["group_position"]
    )

    # -------------------------
    # Tournament points
    # -------------------------

    results["points"] = results["#"].map({
        1: 10,
        2: 6,
        3: 4,
        4: 4,
        5: 2,
        6: 1,
    }).fillna(0).astype(int)

    # -------------------------
    # Bonus points
    # -------------------------
    round_bonus = bonus_points[
        (bonus_points["season"] == season) &
        (bonus_points["round"] == round)
    ].copy()

    # See bonus_points_for() for the rules
    round_bonus["bonus_points"] = round_bonus["bonus"].apply(
        bonus_points_for
    )

    bonus_totals = (
        round_bonus
        .groupby("player_id")["bonus_points"]
        .sum()
    )

    results["bonus_points"] = (
        results["player_id"]
        .map(bonus_totals)
        .fillna(0)
        .astype(int)
    )

    # -------------------------
    # Total points
    # -------------------------
    results["total_points"] = (
        results["points"] +
        results["bonus_points"]
    )

    # -------------------------
    # Final ordering
    # -------------------------
    results = results.sort_values(
        "#"
    ).reset_index(drop=True)

    # -------------------------
    # Final columns
    # -------------------------
    results = results[
        [
            "#",
            "player_id",
            "matches_played",
            "matches_won",
            "matches_lost",
            "legs_played",
            "legs_won",
            "legs_lost",
            "leg_difference",
            "points",
            "bonus_points",
            "total_points",
        ]
    ]

    return results


def calculate_round_info(season, round, matches, bonus_points):

    # -------------------------
    # Round matches
    # -------------------------
    round_matches = matches[
        (matches["season"] == season) &
        (matches["round"] == round)
    ].copy()

    # -------------------------
    # Date
    # -------------------------
    date = round_matches["date"].iloc[0]

    # -------------------------
    # Number of players
    # -------------------------
    players = sorted(
        set(round_matches["player1_id"]) |
        set(round_matches["player2_id"])
    )

    number_of_players = len(players)

    # -------------------------
    # Matches played
    # -------------------------
    matches_played = len(round_matches)

    # -------------------------
    # Legs played
    # -------------------------
    legs_played = (
        round_matches["player1_score"] +
        round_matches["player2_score"]
    ).sum()

    # -------------------------
    # Highest checkout
    # -------------------------
    round_bonus = bonus_points[
        (bonus_points["season"] == season) &
        (bonus_points["round"] == round)
    ].copy()

    checkout_values = round_bonus[
        round_bonus["bonus"] < 180
    ]

    if len(checkout_values) > 0:

        highest_checkout = checkout_values["bonus"].max()

        highest_checkout_by = (
            checkout_values[
                checkout_values["bonus"] == highest_checkout
            ]["player_id"]
            .unique()
            .tolist()
        )

    else:
        highest_checkout = None
        highest_checkout_by = []

    # -------------------------
    # 180s
    # -------------------------
    one_eighties = round_bonus[
        round_bonus["bonus"] == 180
    ]

    total_180s = len(one_eighties)

    one_eighties_by = (
        one_eighties
        .groupby("player_id")
        .size()
        .sort_values(ascending=False)
        .to_dict()
    )

    round_results = calculate_round_results(season, round, matches, bonus_points)
    podium = {
        "winner": round_results.loc[round_results["#"] == 1, "player_id"].iloc[0],
        "second": round_results.loc[round_results["#"] == 2, "player_id"].iloc[0],
        "third": round_results.loc[round_results["#"] == 3, "player_id"].iloc[0]
    }

    
    # -------------------------
    # Return round information
    # -------------------------
    return {
        "date": str(date.date()),
        "number_of_players": int(number_of_players),
        "players": players,
        "matches_played": int(matches_played),
        "legs_played": int(legs_played),
        "highest_checkout": (
            int(highest_checkout)
            if highest_checkout is not None
            else None
        ),
        "highest_checkout_by": highest_checkout_by,
        "180s": int(total_180s),
        "180s_by": {
            player_id: int(count)
            for player_id, count in one_eighties_by.items()
        },
        "podium": podium
    }


def calculate_season_round_results(season, matches, bonus_points):
    """
    Results of every round of a season: {round_number: dataframe}.
    """

    rounds = (
        matches[matches["season"] == season]["round"]
        .drop_duplicates()
        .sort_values()
    )

    return {
        int(round): calculate_round_results(
            season,
            int(round),
            matches,
            bonus_points
        )
        for round in rounds
    }


def calculate_season_standings(
    season,
    matches,
    bonus_points,
    until_round=None,
    round_results=None,
):
    """
    Season table after `until_round` (all rounds if None).

    `round_results` can be passed in to avoid recalculating
    every round (see calculate_season_round_results()).
    """

    if round_results is None:
        round_results = calculate_season_round_results(
            season,
            matches,
            bonus_points
        )

    round_results = [
        df for round, df in round_results.items()
        if until_round is None or round <= until_round
    ]

    # -------------------------
    # Aggregate results
    # -------------------------
    standings = pd.concat(
        round_results,
        ignore_index=True
    )

    standings["nights_won"] = (
        standings["#"] == 1
    )

    standings["finals"] = (
        standings["#"] <= 2
    )

    standings["semi_finals"] = (
        standings["#"] <= 4
    )

    standings = (
        standings
        .groupby("player_id", as_index=False)
        .agg({
            "matches_played": "sum",
            "matches_won": "sum",
            "matches_lost": "sum",
            "legs_played": "sum",
            "legs_won": "sum",
            "legs_lost": "sum",
            "points": "sum",
            "bonus_points": "sum",
            "total_points": "sum",
            "nights_won": "sum",
            "finals": "sum",
            "semi_finals": "sum",
        })
    )

    # -------------------------
    # Leg difference
    # -------------------------
    standings["leg_difference"] = (
        standings["legs_won"] -
        standings["legs_lost"]
    )

    # -------------------------
    # Sort standings
    # -------------------------
    standings = standings.sort_values(
        [
            "total_points",
            "points",
            "leg_difference",
            "legs_won",
        ],
        ascending=[False, False, False, False]
    ).reset_index(drop=True)

    # -------------------------
    # Assign position
    # -------------------------
    standings["#"] = range(
        1,
        len(standings) + 1
    )

    # -------------------------
    # Final columns
    # -------------------------
    standings = standings[
        [
            "#",
            "player_id",
            "nights_won",
            "finals",
            "semi_finals",
            "matches_played",
            "matches_won",
            "matches_lost",
            "legs_played",
            "legs_won",
            "legs_lost",
            "leg_difference",
            "points",
            "bonus_points",
            "total_points",
        ]
    ]

    return standings


def calculate_season_info(
    season,
    matches,
    bonus_points,
):

    # -------------------------
    # Season matches
    # -------------------------
    season_matches = matches[
        matches["season"] == season
    ].copy()

    # -------------------------
    # Dates
    # -------------------------
    dates = (
        season_matches["date"]
        .drop_duplicates()
        .sort_values()
        .dt.strftime("%Y-%m-%d")
        .tolist()
    )

    # -------------------------
    # Number of rounds
    # -------------------------
    rounds = season_matches["round"].nunique()

    # -------------------------
    # Number of players
    # -------------------------
    players = sorted(
        set(season_matches["player1_id"]) |
        set(season_matches["player2_id"])
    )

    number_of_players = len(players)

    # -------------------------
    # Matches played
    # -------------------------
    matches_played = len(season_matches)

    # -------------------------
    # Legs played
    # -------------------------
    legs_played = (
        season_matches["player1_score"] +
        season_matches["player2_score"]
    ).sum()

    # -------------------------
    # Season bonus
    # -------------------------
    season_bonus = bonus_points[
        bonus_points["season"] == season
    ].copy()

    # -------------------------
    # Highest checkout
    # -------------------------
    checkout_values = season_bonus[
        season_bonus["bonus"] < 180
    ]

    if len(checkout_values) > 0:

        highest_checkout = checkout_values["bonus"].max()

        highest_checkout_by = (
            checkout_values[
                checkout_values["bonus"] == highest_checkout
            ]["player_id"]
            .unique()
            .tolist()
        )

    else:

        highest_checkout = None
        highest_checkout_by = []

    # -------------------------
    # 180s
    # -------------------------
    one_eighties = season_bonus[
        season_bonus["bonus"] == 180
    ]

    total_180s = len(one_eighties)

    one_eighties_by = (
        one_eighties
        .groupby("player_id")
        .size()
        .sort_values(ascending=False)
        .to_dict()
    )

    # -------------------------
    # Round by round progression
    # -------------------------
    history = calculate_season_progression(
        season,
        matches,
        bonus_points,
    )

    # -------------------------
    # Return
    # -------------------------
    return {
        "dates": dates,
        "rounds": int(rounds),
        "players": int(number_of_players),
        "player_ids": players,
        "matches_played": int(matches_played),
        "legs_played": int(legs_played),
        "highest_checkout": (
            int(highest_checkout)
            if highest_checkout is not None
            else None
        ),
        "highest_checkout_by": highest_checkout_by,
        "180s": int(total_180s),
        "180s_by": {
            player_id: int(count)
            for player_id, count in one_eighties_by.items()
        },
        "history": history,
    }


def calculate_season_progression(
    season,
    matches,
    bonus_points,
):
    """
    One row per player per round they played.

    round_*      -> what the player got in that round only
    position /
    total_points -> the season table after that round
    """

    round_results = calculate_season_round_results(
        season,
        matches,
        bonus_points
    )

    history = []
    previous_positions = {}

    for round, round_df in round_results.items():

        table = calculate_season_standings(
            season,
            matches,
            bonus_points,
            until_round=round,
            round_results=round_results,
        ).set_index("player_id")

        for _, row in round_df.iterrows():

            player_id = row["player_id"]
            position = int(table.loc[player_id, "#"])
            previous = previous_positions.get(player_id)

            history.append({
                "round": round,
                "player_id": player_id,
                "round_position": int(row["#"]),
                "round_points": int(row["points"]),
                "round_bonus_points": int(row["bonus_points"]),
                "round_total_points": int(row["total_points"]),
                "position": position,
                "position_change": (
                    None if previous is None
                    else previous - position
                ),
                "total_points": int(
                    table.loc[player_id, "total_points"]
                ),
            })

        previous_positions = {
            player_id: int(row["#"])
            for player_id, row in table.iterrows()
        }

    return history

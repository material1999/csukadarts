"""
Reading and writing the website's CSV files.

The CSVs in the repository are the permanent history. The app only writes
them on export.
"""

import csv
import io
import os
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = APP_DIR.parent.parent

# The standings rules are shared with the website.
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import pandas as pd  # noqa: E402
import utils  # noqa: E402

MATCH_HEADER = [
    "year", "month", "day", "round", "phase",
    "player1_id", "player1_score", "player2_id", "player2_score",
]


def root():
    """Repository whose data is used (overridable for tests)."""
    return Path(os.environ.get("CSUKA_ROOT", PROJECT_ROOT))


def results_dir():
    return root() / "public" / "results"


def bonus_file():
    return results_dir() / "bonus_points.csv"


def tiebreak_file():
    return results_dir() / "tiebreaks.csv"


def bio_file():
    return root() / "src" / "assets" / "players" / "player_bio.csv"


def read_rows(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, delimiter=";"))


def players():
    """{player_id: name} in the order of player_bio.csv."""
    return {row["player_id"]: row["player"] for row in read_rows(bio_file())}


def round_file(season, number):
    return results_dir() / str(season) / f"round{number}.csv"


def past_rounds():
    """[(season, number)], newest first."""
    found = []
    for path in results_dir().glob("*/round*.csv"):
        season, number = path.parent.name, path.stem.removeprefix("round")
        if season.isdigit() and number.isdigit():
            found.append((int(season), int(number)))
    return sorted(found, reverse=True)


def round_date(season, number):
    rows = read_rows(round_file(season, number))
    if not rows:
        return None
    first = rows[0]
    return f"{int(first['year'])}-{int(first['month']):02d}-{int(first['day']):02d}"


def past_round(season, number):
    """Matches, group table and bonuses of an exported round, or None."""
    rows = read_rows(round_file(season, number))
    if not rows:
        return None

    frame = pd.DataFrame(rows)
    frame["season"] = season
    frame["round"] = number
    frame["player1_score"] = frame["player1_score"].astype(int)
    frame["player2_score"] = frame["player2_score"].astype(int)

    ties = {
        row["player_id"]: int(row["rank"])
        for row in read_rows(tiebreak_file())
        if int(row["season"]) == season and int(row["round"]) == number
    }

    bonuses = [
        row for row in read_rows(bonus_file())
        if int(row["season"]) == season and int(row["round"]) == number
    ]

    one80s = {}
    checkouts = []
    for row in bonuses:
        if int(row["bonus"]) == 180:
            one80s[row["player_id"]] = one80s.get(row["player_id"], 0) + 1
        else:
            checkouts.append((row["player_id"], int(row["bonus"])))

    return {
        "date": round_date(season, number),
        "matches": [
            {
                "phase": row["phase"],
                "p1": row["player1_id"],
                "s1": int(row["player1_score"]),
                "p2": row["player2_id"],
                "s2": int(row["player2_score"]),
            }
            for row in rows
        ],
        "table": utils.calculate_round_group(
            season, number, frame, ties
        ).to_dict(orient="records"),
        "one80s": one80s,
        "checkouts": checkouts,
    }


# -------------------------
# Writing
# -------------------------

def full_table(season, number, current=None):
    """
    The round's final table with its points and the season position after it,
    calculated by the website's own code. `current` stands in for a round that
    may not be exported yet: {"matches": [rows], "bonus": [rows], "ties": {}},
    rows as in the CSV files.
    """
    numbers = [n for s, n in past_rounds() if s == season and n <= number]
    if current:
        numbers = [n for n in numbers if n != number]

    match_rows = [
        row for n in numbers for row in read_rows(round_file(season, n))
    ]
    bonus_rows = [
        row for row in read_rows(bonus_file())
        if int(row["season"]) == season and int(row["round"]) <= number
        and not (current and int(row["round"]) == number)
    ]
    if current:
        match_rows += current["matches"]
        bonus_rows += current["bonus"]

    matches, bonus = utils.prepare_data(
        pd.DataFrame(match_rows),
        pd.DataFrame(bonus_rows, columns=["season", "round", "player_id", "bonus"]),
    )

    results = {
        int(n): utils.calculate_round_results(
            season, int(n), matches, bonus,
            current["ties"] if current and n == number else None,
        )
        for n in sorted(matches["round"].unique())
    }

    def season_table(until):
        table = utils.calculate_season_standings(
            season, matches, bonus, until_round=until, round_results=results)
        return {row["player_id"]: row for row in table.to_dict(orient="records")}

    after = season_table(number)
    before = season_table(number - 1) if min(results) < number else {}
    leader = max(row["total_points"] for row in after.values())

    table = results[number].to_dict(orient="records")
    for row in table:
        standing = after[row["player_id"]]
        previous = before.get(row["player_id"])
        row["season_position"] = standing["#"]
        row["season_move"] = previous["#"] - standing["#"] if previous else None
        row["season_behind"] = leader - standing["total_points"]
    return table


def write_text(path, text):
    """Replace a file in one step, keeping its line endings."""
    newline = "\n"
    if path.exists() and b"\r\n" in path.read_bytes():
        newline = "\r\n"

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "w", encoding="utf-8", newline=newline) as handle:
        handle.write(text)
    os.replace(temporary, path)


def to_csv(header, rows):
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue()


def replace_round_rows(path, header, season, number, new_rows):
    """
    Swap the rows of one round in a season;round;... file, keeping the other
    lines as they are and the file in season/round order.
    """
    if path.exists():
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    else:
        lines = [";".join(header)]

    head, body = lines[0], [line for line in lines[1:] if line.strip()]

    def key(line):
        parts = line.split(";")
        return int(parts[0]), int(parts[1])

    before = [line for line in body if key(line) < (season, number)]
    after = [line for line in body if key(line) > (season, number)]
    new = [";".join(str(value) for value in row) for row in new_rows]

    write_text(path, "\n".join([head, *before, *new, *after]) + "\n")


def add_career_180s(changes):
    """Add {player_id: count} to career_180s. Returns players skipped."""
    lines = bio_file().read_text(encoding="utf-8-sig").splitlines()
    header = lines[0].split(";")
    id_column = header.index("player_id")
    column = header.index("career_180s")
    skipped = []

    for index in range(1, len(lines)):
        parts = lines[index].split(";")
        if len(parts) <= max(id_column, column):
            continue

        change = changes.get(parts[id_column], 0)
        if not change:
            continue

        current = parts[column].strip()
        if current and not current.isdigit():
            skipped.append(parts[id_column])
            continue

        parts[column] = str(max(0, int(current or 0) + change))
        lines[index] = ";".join(parts)

    write_text(bio_file(), "\n".join(lines) + "\n")
    return skipped

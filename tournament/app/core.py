"""
Rounds in progress: the SQLite database and everything that changes it.

Every action is committed as soon as it is made.
"""

import datetime
import os
import sqlite3
from contextlib import contextmanager
from itertools import combinations
from pathlib import Path

from . import repo, schedule

SCHEMA = """
CREATE TABLE IF NOT EXISTS rounds (
    id INTEGER PRIMARY KEY,
    season INTEGER NOT NULL,
    number INTEGER NOT NULL,
    date TEXT NOT NULL,
    boards INTEGER NOT NULL,
    group_legs INTEGER NOT NULL,
    semi_legs INTEGER NOT NULL,
    final_legs INTEGER NOT NULL,
    bronze INTEGER NOT NULL,
    markers INTEGER NOT NULL,
    self_marking INTEGER NOT NULL DEFAULT 0,
    bronze_legs INTEGER NOT NULL DEFAULT 0,
    UNIQUE (season, number)
);
CREATE TABLE IF NOT EXISTS round_players (
    round_id INTEGER NOT NULL REFERENCES rounds ON DELETE CASCADE,
    player_id TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    tie_rank INTEGER,
    PRIMARY KEY (round_id, player_id)
);
CREATE TABLE IF NOT EXISTS matches (
    id INTEGER PRIMARY KEY,
    round_id INTEGER NOT NULL REFERENCES rounds ON DELETE CASCADE,
    phase TEXT NOT NULL,
    turn INTEGER NOT NULL,
    board INTEGER NOT NULL,
    p1 TEXT NOT NULL,
    p2 TEXT NOT NULL,
    s1 INTEGER,
    s2 INTEGER,
    marker TEXT
);
CREATE TABLE IF NOT EXISTS bonuses (
    id INTEGER PRIMARY KEY,
    round_id INTEGER NOT NULL REFERENCES rounds ON DELETE CASCADE,
    player_id TEXT NOT NULL,
    value INTEGER NOT NULL
);
"""

PHASE_ORDER = {"group": 0, "semi": 1, "bronze": 2, "final": 3}


class RoundError(ValueError):
    """A request that breaks a rule; the message is shown to the user."""


def database_path():
    return Path(os.environ.get(
        "CSUKA_DB", repo.APP_DIR.parent / "data" / "tournament.db"
    ))


@contextmanager
def connect():
    """One transaction: committed on success, rolled back on error."""
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    # add the settings that older databases don't have yet
    columns = [r["name"] for r in db.execute("PRAGMA table_info(rounds)")]
    for column in ("self_marking", "bronze_legs"):
        if column not in columns:
            db.execute(
                f"ALTER TABLE rounds ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0")
    try:
        with db:
            yield db
    finally:
        db.close()


# -------------------------
# Reading
# -------------------------

def list_rounds(db):
    return db.execute(
        "SELECT * FROM rounds ORDER BY season DESC, number DESC"
    ).fetchall()


def get_round(db, round_id):
    row = db.execute("SELECT * FROM rounds WHERE id = ?", (round_id,)).fetchone()
    if row is None:
        raise RoundError("This round does not exist.")
    return row


def matches(db, round_id):
    rows = db.execute(
        "SELECT * FROM matches WHERE round_id = ?", (round_id,)
    ).fetchall()
    return sorted(
        (dict(row) for row in rows),
        key=lambda m: (PHASE_ORDER[m["phase"]], m["turn"], m["board"]),
    )


def round_players(db, round_id):
    return db.execute(
        "SELECT * FROM round_players WHERE round_id = ?", (round_id,)
    ).fetchall()


def next_number(db, season):
    used = [number for s, number in repo.past_rounds() if s == season]
    used += [
        row["number"] for row in db.execute(
            "SELECT number FROM rounds WHERE season = ?", (season,)
        )
    ]
    return max(used, default=0) + 1


def group_table(db, round_id):
    """Standings from the matches played so far, everyone included."""
    entries = round_players(db, round_id)
    ties = {
        row["player_id"]: row["tie_rank"]
        for row in entries if row["tie_rank"] is not None
    }
    played = [
        {
            "season": 0, "round": 0, "phase": "group",
            "player1_id": m["p1"], "player1_score": m["s1"],
            "player2_id": m["p2"], "player2_score": m["s2"],
        }
        for m in matches(db, round_id)
        if m["phase"] == "group" and m["s1"] is not None
    ]

    table = []
    if played:
        table = repo.utils.calculate_round_group(
            0, 0, repo.pd.DataFrame(played), ties
        ).to_dict(orient="records")

    listed = {row["player_id"] for row in table}
    for entry in entries:
        if entry["player_id"] not in listed:
            table.append({
                "player_id": entry["player_id"],
                "matches_played": 0, "matches_won": 0, "matches_lost": 0,
                "legs_played": 0, "legs_won": 0, "legs_lost": 0,
                "leg_difference": 0,
            })

    # stable sort: the head-to-head order from above is kept
    table.sort(key=lambda r: (
        -r["matches_won"], -r["leg_difference"], -r["legs_won"]
    ))
    active = {row["player_id"]: row["active"] for row in entries}
    for position, row in enumerate(table, start=1):
        row["#"] = position
        row["active"] = active[row["player_id"]]
    return table


def level_ties(db, round_id):
    """
    Players that points, leg difference, legs won and head-to-head cannot
    separate: [{"players": [...], "position": n, "resolved": bool}].
    """
    table = group_table(db, round_id)
    played = [
        m for m in matches(db, round_id)
        if m["phase"] == "group" and m["s1"] is not None
    ]
    ranks = {
        row["player_id"]: row["tie_rank"] for row in round_players(db, round_id)
    }

    def key(row):
        return (row["matches_won"], row["leg_difference"], row["legs_won"])

    clusters = {}
    for row in table:
        if row["matches_played"]:
            clusters.setdefault(key(row), []).append(row)

    ties = []
    for rows in clusters.values():
        ids = {row["player_id"] for row in rows}
        head = {player: [0, 0] for player in ids}
        for m in played:
            if m["p1"] in ids and m["p2"] in ids:
                for player, won, lost in (
                    (m["p1"], m["s1"], m["s2"]), (m["p2"], m["s2"], m["s1"])
                ):
                    head[player][0] += won > lost
                    head[player][1] += won - lost

        level = {}
        for row in rows:
            level.setdefault(tuple(head[row["player_id"]]), []).append(row)

        for group in level.values():
            if len(group) > 1:
                players = [row["player_id"] for row in group]
                ties.append({
                    "players": players,
                    "position": min(row["#"] for row in group),
                    "resolved": sorted(
                        ranks[p] or 0 for p in players
                    ) == list(range(1, len(players) + 1)),
                })
    return ties


def bonuses(db, round_id):
    rows = db.execute(
        "SELECT * FROM bonuses WHERE round_id = ? ORDER BY id", (round_id,)
    ).fetchall()
    one80s, checkouts = {}, []
    for row in rows:
        if row["value"] == 180:
            one80s[row["player_id"]] = one80s.get(row["player_id"], 0) + 1
        else:
            checkouts.append(dict(row))

    highest = max((c["value"] for c in checkouts), default=None)
    holders = list(dict.fromkeys(
        c["player_id"] for c in checkouts if c["value"] == highest
    ))
    return {
        "one80s": one80s,
        "checkouts": checkouts,
        "highest": highest,
        "holders": holders,
    }


def queue(db, round_id):
    """
    What is on each board: the first unplayed match of every board, marked
    ready if nobody in it is needed on an earlier one.
    """
    pending = sorted(
        (m for m in matches(db, round_id) if m["s1"] is None),
        key=lambda m: (PHASE_ORDER[m["phase"]], m["turn"], m["board"]),
    )
    boards = {}
    for match in pending:
        boards.setdefault(match["board"], []).append(match)

    busy, result = set(), []
    for match in pending:
        line = boards[match["board"]]
        if line[0] is not match:
            continue
        people = {match["p1"], match["p2"], match["marker"]} - {None}
        waiting = sorted(people & busy)
        if not waiting:
            busy |= people
        result.append({
            "board": match["board"],
            "match": match,
            "waiting_for": waiting,
            "next": line[1] if len(line) > 1 else None,
        })

    return sorted(result, key=lambda entry: entry["board"])


def finished(db, round_id):
    all_matches = matches(db, round_id)
    final = [m for m in all_matches if m["phase"] == "final"]
    return bool(final) and all(m["s1"] is not None for m in all_matches)


# -------------------------
# Changing
# -------------------------

def create_round(db, season, number, date, player_ids, boards,
                 group_legs=2, semi_legs=3, final_legs=4,
                 bronze=False, markers=True, seed=None, self_marking=False, bronze_legs=None):
    player_ids = list(dict.fromkeys(player_ids))
    known = repo.players()
    if bronze_legs is None:
        bronze_legs = semi_legs

    if len(player_ids) < 4:
        raise RoundError("Select at least 4 players (two semi-finals).")
    if any(player not in known for player in player_ids):
        raise RoundError("Every player must be listed in player_bio.csv.")
    if boards < 1 or number < 1 or min(group_legs, semi_legs, final_legs, bronze_legs) < 1:
        raise RoundError("Boards, round number and legs must be at least 1.")

    try:
        day = datetime.date.fromisoformat(date)
    except ValueError:
        raise RoundError("Enter a valid date.") from None
    if day.year != season:
        raise RoundError("The season must match the year of the date.")

    if (season, number) in repo.past_rounds() or db.execute(
        "SELECT 1 FROM rounds WHERE season = ? AND number = ?",
        (season, number),
    ).fetchone():
        raise RoundError(f"Round {number} of {season} already exists.")

    round_id = db.execute(
        "INSERT INTO rounds (season, number, date, boards, group_legs,"
        " semi_legs, final_legs, bronze, markers, self_marking, bronze_legs)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (season, number, date, boards, group_legs, semi_legs, final_legs,
         int(bronze), int(markers), int(markers and self_marking),
         bronze_legs),
    ).lastrowid

    db.executemany(
        "INSERT INTO round_players (round_id, player_id) VALUES (?, ?)",
        [(round_id, player) for player in player_ids],
    )
    _schedule_group(db, round_id, seed)
    return round_id


def _schedule_group(db, round_id, seed=None):
    """(Re)schedule every group match that has not been played."""
    round_row = get_round(db, round_id)
    db.execute(
        "DELETE FROM matches WHERE round_id = ? AND s1 IS NULL", (round_id,)
    )
    active = [
        row["player_id"] for row in round_players(db, round_id) if row["active"]
    ]
    played = matches(db, round_id)
    done = {frozenset((m["p1"], m["p2"])) for m in played}

    board_start, marker_start = {}, {}
    for m in played:
        for player in (m["p1"], m["p2"]):
            counts = board_start.setdefault(player, {})
            counts[m["board"]] = counts.get(m["board"], 0) + 1
        if m["marker"]:
            marker_start[m["marker"]] = marker_start.get(m["marker"], 0) + 1

    turns = schedule.generate(
        [pair for pair in combinations(active, 2) if frozenset(pair) not in done],
        active,
        round_row["boards"],
        markers=bool(round_row["markers"]),
        self_marking=bool(round_row["self_marking"]),
        board_start=board_start,
        marker_start=marker_start,
        seed=seed,
    )

    first = max((m["turn"] for m in played), default=0) + 1
    for turn, turn_matches in enumerate(turns, start=first):
        for m in turn_matches:
            _insert(db, round_id, "group", turn, m["board"],
                    m["p1"], m["p2"], m["marker"])


def _insert(db, round_id, phase, turn, board, p1, p2, marker):
    db.execute(
        "INSERT INTO matches (round_id, phase, turn, board, p1, p2, marker)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (round_id, phase, turn, board, p1, p2, marker),
    )


def _get_match(db, round_id, match_id):
    row = db.execute(
        "SELECT * FROM matches WHERE id = ? AND round_id = ?",
        (match_id, round_id),
    ).fetchone()
    if row is None:
        raise RoundError("This match no longer exists. Reload the page.")
    return row


def _check_editable(db, round_id, phase):
    """A result can't change once a later phase that depends on it has one."""
    later = {"group": ("semi", "bronze", "final"), "semi": ("bronze", "final")}
    for match in matches(db, round_id):
        if match["phase"] in later.get(phase, ()) and match["s1"] is not None:
            raise RoundError(
                "A later knockout match already has a result. Clear that first."
            )


def _drop_knockout_after(db, round_id, phase):
    """Unplayed knockout matches are rebuilt from the new results."""
    later = {"group": ("semi", "bronze", "final"), "semi": ("bronze", "final")}
    for name in later.get(phase, ()):
        db.execute(
            "DELETE FROM matches WHERE round_id = ? AND phase = ?",
            (round_id, name),
        )


def set_result(db, round_id, match_id, s1, s2):
    round_row = get_round(db, round_id)
    match = _get_match(db, round_id, match_id)
    phase = match["phase"]
    target = round_row[f"{phase}_legs"]
    # rounds created before the bronze match had its own length
    if not target:
        target = round_row["semi_legs"]

    if max(s1, s2) != target or min(s1, s2) < 0 or s1 == s2:
        raise RoundError(f"The winner of this match needs exactly {target} legs.")

    _check_editable(db, round_id, phase)
    _drop_knockout_after(db, round_id, phase)
    db.execute(
        "UPDATE matches SET s1 = ?, s2 = ? WHERE id = ?", (s1, s2, match_id)
    )
    sync(db, round_id)


def clear_result(db, round_id, match_id):
    match = _get_match(db, round_id, match_id)
    _check_editable(db, round_id, match["phase"])
    _drop_knockout_after(db, round_id, match["phase"])
    db.execute("UPDATE matches SET s1 = NULL, s2 = NULL WHERE id = ?", (match_id,))
    sync(db, round_id)


def set_marker(db, round_id, match_id, marker):
    match = _get_match(db, round_id, match_id)
    names = {row["player_id"] for row in round_players(db, round_id)}
    if marker and (marker not in names or marker in (match["p1"], match["p2"])):
        raise RoundError("The marker can't be one of the two players.")
    db.execute(
        "UPDATE matches SET marker = ? WHERE id = ?", (marker or None, match_id)
    )


def sync(db, round_id):
    """Create the knockout matches as soon as their players are known."""
    all_matches = matches(db, round_id)
    group = [m for m in all_matches if m["phase"] == "group"]
    semis = [m for m in all_matches if m["phase"] == "semi"]

    if not semis:
        if any(m["s1"] is None for m in group):
            return
        if any(
            tie["position"] <= 6 and not tie["resolved"]
            for tie in level_ties(db, round_id)
        ):
            return
        top = [
            r["player_id"] for r in group_table(db, round_id) if r["active"]
        ][:4]
        _add_knockout(db, round_id, "semi",
                      [(top[0], top[3]), (top[1], top[2])])

    elif (
        all(m["s1"] is not None for m in semis)
        and not any(m["phase"] == "final" for m in all_matches)
    ):
        winners = [m["p1"] if m["s1"] > m["s2"] else m["p2"] for m in semis]
        losers = [m["p2"] if m["s1"] > m["s2"] else m["p1"] for m in semis]
        if get_round(db, round_id)["bronze"]:
            _add_knockout(db, round_id, "bronze", [tuple(losers)])
        _add_knockout(db, round_id, "final", [tuple(winners)])


def _add_knockout(db, round_id, phase, pairs):
    round_row = get_round(db, round_id)
    existing = matches(db, round_id)
    turn = max(m["turn"] for m in existing) + 1
    active = [
        row["player_id"] for row in round_players(db, round_id) if row["active"]
    ]
    duty = {player: 0 for player in active}
    for m in existing:
        if m["marker"] in duty:
            duty[m["marker"]] += 1

    playing = {player for pair in pairs for player in pair}
    together = (
        len(pairs) > 1 and round_row["boards"] >= len(pairs)
        and (not round_row["markers"] or round_row["self_marking"]
             or len(set(active) - playing) >= len(pairs))
    )

    used = set()
    for index, (p1, p2) in enumerate(pairs):
        marker = None
        if round_row["markers"]:
            unavailable = playing | used if together else {p1, p2}
            free = [p for p in active if p not in unavailable]
            if free:
                marker = min(free, key=lambda p: duty[p])
                duty[marker] += 1
                used.add(marker)
        _insert(db, round_id, phase,
                turn if together else turn + index,
                index + 1 if together else 1,
                p1, p2, marker)


def resolve_tie(db, round_id, ranks):
    """ranks: {player_id: 1, 2, ...} for one level group."""
    players = set(ranks)
    if not any(set(t["players"]) == players for t in level_ties(db, round_id)):
        raise RoundError("Those players are not tied. Reload the page.")
    if sorted(ranks.values()) != list(range(1, len(ranks) + 1)):
        raise RoundError("Give every tied player a different place.")
    _check_editable(db, round_id, "group")
    _drop_knockout_after(db, round_id, "group")
    db.executemany(
        "UPDATE round_players SET tie_rank = ?"
        " WHERE round_id = ? AND player_id = ?",
        [(rank, round_id, player) for player, rank in ranks.items()],
    )
    sync(db, round_id)


def change_players(db, round_id, add=None, remove=None, seed=None):
    """Late arrival or dropout: only unplayed matches are rescheduled."""
    if any(m["phase"] != "group" for m in matches(db, round_id)):
        raise RoundError("Players can only change during the group stage.")

    entries = {r["player_id"]: r for r in round_players(db, round_id)}

    if add:
        if add not in repo.players():
            raise RoundError("Unknown player.")
        if add in entries and entries[add]["active"]:
            raise RoundError("This player is already in the round.")
        db.execute(
            "INSERT INTO round_players (round_id, player_id) VALUES (?, ?)"
            " ON CONFLICT (round_id, player_id) DO UPDATE SET active = 1",
            (round_id, add),
        )

    if remove:
        if remove not in entries or not entries[remove]["active"]:
            raise RoundError("This player is not in the round.")
        if sum(r["active"] for r in entries.values()) <= 4:
            raise RoundError("A round needs at least 4 players.")
        has_played = any(
            m["s1"] is not None and remove in (m["p1"], m["p2"])
            for m in matches(db, round_id)
        )
        if has_played:
            db.execute(
                "UPDATE round_players SET active = 0"
                " WHERE round_id = ? AND player_id = ?", (round_id, remove))
        else:
            db.execute(
                "DELETE FROM round_players"
                " WHERE round_id = ? AND player_id = ?", (round_id, remove))
        # a played match keeps its result, but not the leaver as marker
        db.execute(
            "UPDATE matches SET marker = NULL"
            " WHERE round_id = ? AND marker = ? AND s1 IS NULL",
            (round_id, remove))

    # ties depend on who plays
    db.execute(
        "UPDATE round_players SET tie_rank = NULL WHERE round_id = ?", (round_id,)
    )
    _schedule_group(db, round_id, seed)
    sync(db, round_id)


def add_180(db, round_id, player_id):
    _add_bonus(db, round_id, player_id, 180)


def remove_180(db, round_id, player_id):
    db.execute(
        "DELETE FROM bonuses WHERE id = (SELECT MAX(id) FROM bonuses"
        " WHERE round_id = ? AND player_id = ? AND value = 180)",
        (round_id, player_id),
    )


def add_checkout(db, round_id, player_id, value):
    if not 2 <= value <= 170:
        raise RoundError("A checkout is between 2 and 170.")
    _add_bonus(db, round_id, player_id, value)


def remove_checkout(db, round_id, bonus_id):
    db.execute(
        "DELETE FROM bonuses WHERE id = ? AND round_id = ? AND value < 180",
        (bonus_id, round_id),
    )


def _add_bonus(db, round_id, player_id, value):
    if player_id not in {r["player_id"] for r in round_players(db, round_id)}:
        raise RoundError("Choose a player from this round.")
    db.execute(
        "INSERT INTO bonuses (round_id, player_id, value) VALUES (?, ?, ?)",
        (round_id, player_id, value),
    )


def delete_round(db, round_id):
    db.execute("DELETE FROM rounds WHERE id = ?", (round_id,))


def remove_exported(season, number):
    """
    Take a round out of the website files: its results file, its bonus and
    tie-break rows, and the 180s it added to the career totals.
    Returns (changed files, warnings).
    """
    added = {}
    had_bonuses = False
    for row in repo.read_rows(repo.bonus_file()):
        if (int(row["season"]), int(row["round"])) == (season, number):
            had_bonuses = True
            if int(row["bonus"]) == 180:
                added[row["player_id"]] = added.get(row["player_id"], 0) - 1

    changed, warnings = [], []
    if added:
        for player in repo.add_career_180s(added):
            warnings.append(
                f"{player}: career_180s is not a number, left unchanged."
            )
        changed.append(repo.bio_file())

    if had_bonuses:
        repo.replace_round_rows(
            repo.bonus_file(), ["season", "round", "player_id", "bonus"],
            season, number, [],
        )
        changed.append(repo.bonus_file())

    if any(
        (int(row["season"]), int(row["round"])) == (season, number)
        for row in repo.read_rows(repo.tiebreak_file())
    ):
        repo.replace_round_rows(
            repo.tiebreak_file(), ["season", "round", "player_id", "rank"],
            season, number, [],
        )
        if not repo.read_rows(repo.tiebreak_file()):
            repo.tiebreak_file().unlink()
        changed.append(repo.tiebreak_file())

    results = repo.round_file(season, number)
    if results.exists():
        results.unlink()
        changed.append(results)

    return [str(path.relative_to(repo.root())) for path in changed], warnings


def delete_round_and_files(db, round_id):
    """Delete a round completely, undoing its export if there was one."""
    row = get_round(db, round_id)
    existing = repo.round_date(row["season"], row["number"])
    delete_round(db, round_id)
    # a results file with another date belongs to a different round
    if existing not in (None, row["date"]):
        return [], []
    return remove_exported(row["season"], row["number"])


def delete_past_round(db, season, number):
    """
    Delete an exported round that is no longer (or never was) in the local
    database. Only the newest one, so the history can't get holes.
    """
    if repo.past_rounds()[:1] != [(season, number)]:
        raise RoundError("Only the newest round can be deleted.")
    db.execute(
        "DELETE FROM rounds WHERE season = ? AND number = ?", (season, number)
    )
    return remove_exported(season, number)


# -------------------------
# Export
# -------------------------

def export_round(db, round_id):
    """
    Write the round to the website's CSV files. Safe to run again after a
    correction. Returns (changed files, warnings).
    """
    if not finished(db, round_id):
        raise RoundError("Finish every match, including the final, first.")

    round_row = get_round(db, round_id)
    season, number = round_row["season"], round_row["number"]
    existing = repo.round_date(season, number)
    if existing and existing != round_row["date"]:
        raise RoundError(
            f"round{number}.csv already exists with another date ({existing})."
        )

    day = datetime.date.fromisoformat(round_row["date"])
    match_file = repo.round_file(season, number)
    repo.write_text(match_file, repo.to_csv(repo.MATCH_HEADER, [
        [day.year, day.month, day.day, number, m["phase"],
         m["p1"], m["s1"], m["p2"], m["s2"]]
        for m in matches(db, round_id)
    ]))
    changed = [match_file]

    round_bonuses = bonuses(db, round_id)
    new_rows = [
        [season, number, player, round_bonuses["highest"]]
        for player in round_bonuses["holders"]
    ] + [
        [season, number, player, 180]
        for player, count in round_bonuses["one80s"].items()
        for _ in range(count)
    ]

    # Career totals move by the difference to what was already exported,
    # so exporting twice doesn't count a 180 twice.
    difference = dict(round_bonuses["one80s"])
    for row in repo.read_rows(repo.bonus_file()):
        if (int(row["season"]), int(row["round"])) == (season, number) \
                and int(row["bonus"]) == 180:
            player = row["player_id"]
            difference[player] = difference.get(player, 0) - 1

    repo.replace_round_rows(
        repo.bonus_file(), ["season", "round", "player_id", "bonus"],
        season, number, new_rows,
    )
    changed.append(repo.bonus_file())

    warnings = []
    if any(difference.values()):
        for player in repo.add_career_180s(difference):
            warnings.append(
                f"{player}: career_180s is not a number, left unchanged."
            )
        changed.append(repo.bio_file())

    ties = [
        [season, number, row["player_id"], row["tie_rank"]]
        for row in round_players(db, round_id) if row["tie_rank"] is not None
    ]
    if ties or repo.tiebreak_file().exists():
        repo.replace_round_rows(
            repo.tiebreak_file(), ["season", "round", "player_id", "rank"],
            season, number, ties,
        )
        changed.append(repo.tiebreak_file())

    return [str(path.relative_to(repo.root())) for path in changed], warnings

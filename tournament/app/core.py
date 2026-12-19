"""
Rounds in progress: the SQLite database and everything that changes it.

Every action is committed as soon as it is made.
"""

import datetime
import os
import sqlite3
import unicodedata
from collections import Counter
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
    skipped INTEGER NOT NULL DEFAULT 0,
    playing INTEGER NOT NULL DEFAULT 0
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
    _migrate(db)
    try:
        with db:
            yield db
    finally:
        db.close()


def _migrate(db):
    """Bring a database made by an earlier version up to date."""
    def columns(table):
        return [r["name"] for r in db.execute(f"PRAGMA table_info({table})")]

    for table, column in (
        ("rounds", "bronze_legs"), ("matches", "skipped"), ("matches", "playing")
    ):
        if column not in columns(table):
            db.execute(
                f"ALTER TABLE {table} ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0")

    # markers were removed
    for table, column in (
        ("rounds", "markers"), ("rounds", "self_marking"), ("matches", "marker")
    ):
        if column in columns(table):
            db.execute(f"ALTER TABLE {table} DROP COLUMN {column}")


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


def _family_name_key(name):
    """Family name, then first name, ignoring accents."""
    first, _, family = name.strip().partition(" ")
    return tuple(
        "".join(
            c for c in unicodedata.normalize("NFKD", part.casefold())
            if not unicodedata.combining(c)
        )
        for part in (family.strip(), first)
    )


def group_table(db, round_id):
    """Standings from the matches played so far, without those who left."""
    entries = [r for r in round_players(db, round_id) if r["active"]]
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

    # the same criteria as above, then family name for those still level
    def record(r):
        return (r["matches_won"], r["leg_difference"], r["legs_won"])

    def head_to_head(row):
        level = {r["player_id"] for r in table if record(r) == record(row)}
        won = difference = 0
        for m in played:
            if m["player1_id"] in level and m["player2_id"] in level:
                for player, own, other in (
                    ("player1_id", "player1_score", "player2_score"),
                    ("player2_id", "player2_score", "player1_score"),
                ):
                    if m[player] == row["player_id"]:
                        won += m[own] > m[other]
                        difference += m[own] - m[other]
        return won, difference

    names = repo.players()
    head = {r["player_id"]: head_to_head(r) for r in table}
    table.sort(key=lambda r: (
        *(-value for value in record(r)),
        *(-value for value in head[r["player_id"]]),
        ties.get(r["player_id"], 0),
        _family_name_key(names.get(r["player_id"], r["player_id"])),
    ))
    for position, row in enumerate(table, start=1):
        row["#"] = position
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


def live(db, round_id):
    """The matches being played right now, by board."""
    return sorted(
        (m for m in matches(db, round_id) if m["playing"]),
        key=lambda m: m["board"],
    )


def boards_used(db, round_id):
    """How many boards can run at once with the players who are here."""
    row = get_round(db, round_id)
    active = sum(r["active"] for r in round_players(db, round_id))
    return schedule.active_boards(active, row["boards"])


def free_boards(db, round_id):
    taken = {m["board"] for m in live(db, round_id)}
    room = max(0, boards_used(db, round_id) - len(taken))
    boards = range(1, get_round(db, round_id)["boards"] + 1)
    return [board for board in boards if board not in taken][:room]


def _playing(matches_):
    return {p for m in matches_ for p in (m["p1"], m["p2"])}


def open_boards(db, round_id):
    """Every board with no match on it: a match can be started on any."""
    taken = {m["board"] for m in live(db, round_id)}
    boards = range(1, get_round(db, round_id)["boards"] + 1)
    return [board for board in boards if board not in taken]


def _games(matches_):
    """{player_id: matches played or in play}."""
    games = Counter()
    for m in matches_:
        if m["s1"] is not None or m["playing"]:
            games.update((m["p1"], m["p2"]))
    return games


def suggestions(db, round_id):
    """
    One match per board of the round, if there are that many, using only people
    who aren't playing: those who have had the fewest matches come first.
    Matches that could all run side by side are picked first; any room left is
    filled with alternatives. The board is only a recommendation (the free one
    the two have used least), None while all are taken. Nothing is stored until
    a match starts.
    """
    all_matches = matches(db, round_id)
    games = _games(all_matches)
    used = Counter(
        (player, m["board"])
        for m in all_matches if m["s1"] is not None or m["playing"]
        for player in (m["p1"], m["p2"])
    )
    waiting = sorted(
        (m for m in all_matches if m["s1"] is None and not m["playing"]),
        key=lambda m: (
            m["skipped"],
            PHASE_ORDER[m["phase"]],
            games[m["p1"]] + games[m["p2"]],
            max(games[m["p1"]], games[m["p2"]]),
            m["turn"],
        ),
    )

    busy = _playing(live(db, round_id))
    startable = [m for m in waiting if not {m["p1"], m["p2"]} & busy]
    count = get_round(db, round_id)["boards"]

    chosen, taken = [], set()
    for match in startable:
        if len(chosen) < count and not {match["p1"], match["p2"]} & taken:
            chosen.append(match)
            taken |= {match["p1"], match["p2"]}
    chosen += [m for m in startable if m not in chosen][:count - len(chosen)]

    free = free_boards(db, round_id)
    unused = list(free)
    result = []
    for match in chosen:
        options = unused or free
        board = min(
            options,
            key=lambda b: used[match["p1"], b] + used[match["p2"], b],
            default=None,
        )
        if board in unused:
            unused.remove(board)
        result.append({
            **match, "board": board,
            "p1_played": games[match["p1"]], "p2_played": games[match["p2"]],
        })

    return result


def finished(db, round_id):
    all_matches = matches(db, round_id)
    final = [m for m in all_matches if m["phase"] == "final"]
    return bool(final) and all(m["s1"] is not None for m in all_matches)


def full_table(db, round_id):
    """The finished round as the website will show it, None until then."""
    if not finished(db, round_id):
        return None

    row = get_round(db, round_id)
    season, number = row["season"], row["number"]
    day = datetime.date.fromisoformat(row["date"])
    bonus = bonuses(db, round_id)
    ties = {
        r["player_id"]: r["tie_rank"]
        for r in round_players(db, round_id) if r["tie_rank"] is not None
    }

    def bonus_row(player, value):
        return {"season": season, "round": number, "player_id": player, "bonus": value}

    return repo.full_table(season, number, {
        "matches": [
            {
                "year": day.year, "month": day.month, "day": day.day,
                "round": number, "phase": m["phase"],
                "player1_id": m["p1"], "player1_score": m["s1"],
                "player2_id": m["p2"], "player2_score": m["s2"],
            }
            for m in matches(db, round_id)
        ],
        "bonus": [bonus_row(p, bonus["highest"]) for p in bonus["holders"]] + [
            bonus_row(p, 180)
            for p, count in bonus["one80s"].items() for _ in range(count)
        ],
        "ties": ties,
    })


# -------------------------
# Changing
# -------------------------

def create_round(db, season, number, date, player_ids, boards,
                 group_legs=2, semi_legs=3, final_legs=4,
                 bronze=False, seed=None, bronze_legs=None):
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
        " semi_legs, final_legs, bronze, bronze_legs)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (season, number, date, boards, group_legs, semi_legs, final_legs,
         int(bronze), bronze_legs),
    ).lastrowid

    db.executemany(
        "INSERT INTO round_players (round_id, player_id) VALUES (?, ?)",
        [(round_id, player) for player in player_ids],
    )
    _schedule_group(db, round_id, seed)
    return round_id


def _schedule_group(db, round_id, seed=None, keep=()):
    """
    (Re)schedule every group match that has not been played, except those in
    `keep`, which stay on their board.
    """
    round_row = get_round(db, round_id)
    for m in matches(db, round_id):
        if m["s1"] is None and m["id"] not in keep:
            db.execute("DELETE FROM matches WHERE id = ?", (m["id"],))
    active = [
        row["player_id"] for row in round_players(db, round_id) if row["active"]
    ]
    played = matches(db, round_id)
    done = {frozenset((m["p1"], m["p2"])) for m in played}

    board_start = {}
    for m in played:
        for player in (m["p1"], m["p2"]):
            counts = board_start.setdefault(player, {})
            counts[m["board"]] = counts.get(m["board"], 0) + 1

    turns = schedule.generate(
        [pair for pair in combinations(active, 2) if frozenset(pair) not in done],
        active,
        round_row["boards"],
        board_start=board_start,
        seed=seed,
    )

    first = max((m["turn"] for m in played), default=0) + 1
    for turn, turn_matches in enumerate(turns, start=first):
        for m in turn_matches:
            _insert(db, round_id, "group", turn, m["board"], m["p1"], m["p2"])


def _insert(db, round_id, phase, turn, board, p1, p2):
    db.execute(
        "INSERT INTO matches (round_id, phase, turn, board, p1, p2)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (round_id, phase, turn, board, p1, p2),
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
        "UPDATE matches SET s1 = ?, s2 = ?, playing = 0 WHERE id = ?", (s1, s2, match_id)
    )
    sync(db, round_id)


def clear_result(db, round_id, match_id):
    match = _get_match(db, round_id, match_id)
    _check_editable(db, round_id, match["phase"])
    _drop_knockout_after(db, round_id, match["phase"])
    db.execute("UPDATE matches SET s1 = NULL, s2 = NULL WHERE id = ?", (match_id,))
    sync(db, round_id)


def start_match(db, round_id, match_id, board):
    """
    Put a match on a board: it is being played from now. A match in play is
    never moved by this: the board and both players have to be free.
    """
    row = get_round(db, round_id)
    match = _get_match(db, round_id, match_id)
    if match["s1"] is not None or match["playing"]:
        raise RoundError("This match can't be started. Reload the page.")

    if not 1 <= board <= row["boards"]:
        raise RoundError("There is no such board.")

    on_boards = live(db, round_id)
    if board in {m["board"] for m in on_boards}:
        raise RoundError("That board is not free.")
    if {match["p1"], match["p2"]} & _playing(on_boards):
        raise RoundError("One of these players is busy on another board.")

    db.execute(
        "UPDATE matches SET playing = 1, board = ?, skipped = 0 WHERE id = ?",
        (board, match_id))


def stop_match(db, round_id, match_id):
    """Started by mistake: back among the matches still to play."""
    _get_match(db, round_id, match_id)
    db.execute("UPDATE matches SET playing = 0 WHERE id = ?", (match_id,))


def skip_match(db, round_id, match_id):
    """
    Suggest something else for this board. Skipped matches are offered last,
    so skipping again goes through all the choices.
    """
    current = {m["id"] for m in suggestions(db, round_id)}
    if match_id not in current:
        raise RoundError("That match is no longer suggested. Reload the page.")
    old = _get_match(db, round_id, match_id)["skipped"]

    db.execute(
        "UPDATE matches SET skipped = 1 + (SELECT MAX(skipped) FROM matches"
        " WHERE round_id = ?) WHERE id = ?", (round_id, match_id))
    if match_id in {m["id"] for m in suggestions(db, round_id)}:
        db.execute("UPDATE matches SET skipped = ? WHERE id = ?", (old, match_id))
        raise RoundError(
            "No other match can start right now, as everyone else is playing.")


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
            r["player_id"] for r in group_table(db, round_id)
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
    """Both semi-finals run side by side if there are two boards."""
    turn = max(m["turn"] for m in matches(db, round_id)) + 1
    together = get_round(db, round_id)["boards"] >= len(pairs)
    for index, (p1, p2) in enumerate(pairs):
        _insert(db, round_id, phase,
                turn if together else turn + index,
                index + 1 if together else 1,
                p1, p2)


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
    """
    Late arrival or dropout: unplayed matches are rescheduled. Matches in
    play stay, unless the player who leaves is in them. A leaver's results are
    deleted too, so that it makes no difference who had already played them.
    """
    if any(m["phase"] != "group" for m in matches(db, round_id)):
        raise RoundError("Players can only change during the group stage.")

    entries = {r["player_id"]: r for r in round_players(db, round_id)}
    keep = {
        m["id"] for m in live(db, round_id) if remove not in (m["p1"], m["p2"])
    }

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
        db.execute(
            "DELETE FROM matches WHERE round_id = ? AND ? IN (p1, p2)",
            (round_id, remove))
        # their 180s and checkouts did happen, so they stay with the round
        threw = db.execute(
            "SELECT 1 FROM bonuses WHERE round_id = ? AND player_id = ?",
            (round_id, remove)).fetchone()
        db.execute(
            "UPDATE round_players SET active = 0 WHERE round_id = ? AND player_id = ?"
            if threw else
            "DELETE FROM round_players WHERE round_id = ? AND player_id = ?",
            (round_id, remove))

    # ties depend on who plays
    db.execute(
        "UPDATE round_players SET tie_rank = NULL WHERE round_id = ?", (round_id,)
    )
    _schedule_group(db, round_id, seed, keep)
    sync(db, round_id)


def _require_unfinished(db, round_id):
    if finished(db, round_id):
        raise RoundError(
            "The round is finished, so 180s and checkouts can't be changed.")


def add_180(db, round_id, player_id):
    _add_bonus(db, round_id, player_id, 180)


def remove_180(db, round_id, player_id):
    _require_unfinished(db, round_id)
    db.execute(
        "DELETE FROM bonuses WHERE id = (SELECT MAX(id) FROM bonuses"
        " WHERE round_id = ? AND player_id = ? AND value = 180)",
        (round_id, player_id),
    )


def add_checkout(db, round_id, player_id, value):
    if not 2 <= value <= 170:
        raise RoundError("A checkout is between 2 and 170.")
    highest = bonuses(db, round_id)["highest"]
    if highest and value < highest:
        raise RoundError(
            f"The highest checkout is already {highest}, so enter {highest} or more.")
    _add_bonus(db, round_id, player_id, value)


def remove_checkout(db, round_id, bonus_id):
    _require_unfinished(db, round_id)
    db.execute(
        "DELETE FROM bonuses WHERE id = ? AND round_id = ? AND value < 180",
        (bonus_id, round_id),
    )


def _add_bonus(db, round_id, player_id, value):
    _require_unfinished(db, round_id)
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

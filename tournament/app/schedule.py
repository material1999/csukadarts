"""
Group-stage scheduler.

A schedule is a list of turns. A turn holds up to one match per board, and
nobody appears twice in a turn (as player or marker).
"""

import math
import random
from collections import defaultdict
from itertools import permutations


def active_boards(player_count, boards, markers, self_marking=False):
    """
    Boards that can run at the same time. A board needs a marker as well as
    two players, unless players may mark their own match.
    """
    per_board = 3 if markers and not self_marking else 2
    return max(1, min(boards, player_count // per_board))


def _order_matches(pairs, limit, rng, attempts=200):
    """Split the pairs into as few turns as possible, with even waiting."""
    best, best_cost = [], None

    for _ in range(attempts):
        remaining = list(pairs)
        turns = []
        last = defaultdict(lambda: -1)

        while remaining:
            left = defaultdict(int)
            for a, b in remaining:
                left[a] += 1
                left[b] += 1

            remaining.sort(key=lambda m: (
                -(left[m[0]] + left[m[1]]),
                last[m[0]] + last[m[1]],
                rng.random(),
            ))

            turn, busy = [], set()
            for a, b in remaining:
                if len(turn) == limit:
                    break
                if a not in busy and b not in busy:
                    turn.append((a, b))
                    busy |= {a, b}

            for match in turn:
                remaining.remove(match)
                last[match[0]] = last[match[1]] = len(turns)

            turns.append(turn)

        seen = {}
        waiting = 0
        for index, turn in enumerate(turns):
            for match in turn:
                for player in match:
                    waiting += (index - seen.get(player, -1)) ** 2
                    seen[player] = index

        cost = (len(turns), waiting)
        if best_cost is None or cost < best_cost:
            best, best_cost = turns, cost

    return best


def _assign_boards(turns, limit, start, rng, steps=60000):
    """
    Give every match a board so that each player uses all boards about
    equally often. `start` is {player: {board: matches already played}}.

    Starts anywhere and keeps swapping (simulated annealing), minimising the
    sum of the squared per-board counts. Matches swap boards inside a turn, or
    places with a match of a nearby turn.

    Returns the turns as lists with one match or None per board.
    """
    counts = defaultdict(int)
    for player, boards in start.items():
        for board, n in boards.items():
            counts[player, board] = n

    # one slot per board in every turn; None = board not used
    slots = [turn + [None] * (limit - len(turn)) for turn in turns]
    for turn in slots:
        rng.shuffle(turn)
        for board, match in enumerate(turn, start=1):
            for player in match or ():
                counts[player, board] += 1

    cost = sum(n * n for n in counts.values())
    best, best_cost = [list(turn) for turn in slots], cost

    def move(match, old, new):
        if old == new:
            return 0
        change = 0
        for player in match or ():
            change += 2 * (counts[player, new] - counts[player, old]) + 2
            counts[player, old] -= 1
            counts[player, new] += 1
        return change

    # the turn each match was first given
    origin = {match: i for i, turn in enumerate(turns) for match in turn}

    def fits(match, turn, slot):
        others = {
            player
            for index, other in enumerate(turn) if other and index != slot
            for player in other
        }
        return not others & set(match)

    temperature = 4.0
    for _ in range(steps if limit > 1 else 0):
        temperature = max(0.05, temperature * 0.9999)
        i = rng.randrange(len(slots))
        a, b = rng.sample(range(limit), 2)
        j = i

        if rng.random() < 0.3:
            # exchange with a match of a turn close by, keeping rests even
            j = i + rng.choice((-1, 1))
            b = rng.randrange(limit)
            if not 0 <= j < len(slots):
                continue
            if not (slots[i][a] and slots[j][b]
                    and fits(slots[j][b], slots[i], a)
                    and abs(origin[slots[i][a]] - j) <= 1
                    and abs(origin[slots[j][b]] - i) <= 1
                    and fits(slots[i][a], slots[j], b)):
                continue

        first, second = slots[i][a], slots[j][b]
        change = move(first, a + 1, b + 1) + move(second, b + 1, a + 1)

        if change <= 0 or rng.random() < math.exp(-change / temperature):
            slots[i][a], slots[j][b] = second, first
            cost += change
            if cost < best_cost:
                best, best_cost = [list(t) for t in slots], cost
        else:
            move(second, a + 1, b + 1)
            move(first, b + 1, a + 1)

    return best


def _assign_markers(turns, players, start, rng):
    """One marker per match, from the players not playing in that turn."""
    counts = {player: start.get(player, 0) for player in players}
    chosen = [()] * len(turns)

    def choose(index):
        playing = {p for match in turns[index] for p in match}
        free = [p for p in players if p not in playing]
        rng.shuffle(free)
        free.sort(key=lambda p: counts[p])
        # the least used players mark
        picked = free[:len(turns[index])]
        rng.shuffle(picked)
        chosen[index] = tuple(picked)
        for player in picked:
            counts[player] += 1

    for index in range(len(turns)):
        choose(index)

    for _ in range(30):
        for index in range(len(turns)):
            for player in chosen[index]:
                counts[player] -= 1
            choose(index)

    return chosen


def generate(pairs, players, boards, markers=True,
             board_start=None, marker_start=None, seed=None,
             self_marking=False):
    """
    Returns [[{"p1", "p2", "board", "marker"}, ...], ...] (one list per turn).
    """
    if not pairs:
        return []

    rng = random.Random(seed)
    limit = active_boards(len(players), boards, markers, self_marking)

    slots = _assign_boards(
        _order_matches(pairs, limit, rng), limit, board_start or {}, rng)
    turns = [[match for match in turn if match] for turn in slots]
    board_choice = [
        [board for board, match in enumerate(turn, start=1) if match]
        for turn in slots
    ]
    marker_choice = (
        _assign_markers(turns, players, marker_start or {}, rng)
        if markers else [()] * len(turns)
    )

    schedule = []
    self_marked = defaultdict(int)
    for turn, turn_boards, turn_markers in zip(turns, board_choice, marker_choice):
        # with too few free players, share out who has to mark their own match
        order = list(range(len(turn)))
        if markers and len(turn_markers) < len(turn):
            rng.shuffle(order)
            order.sort(key=lambda i: -sum(self_marked[p] for p in turn[i]))
            for i in order[len(turn_markers):]:
                for player in turn[i]:
                    self_marked[player] += 1
        marker_of = dict(zip(order, turn_markers))

        matches = [
            {
                "p1": a,
                "p2": b,
                "board": turn_boards[i],
                "marker": marker_of.get(i),
            }
            for i, (a, b) in enumerate(turn)
        ]
        schedule.append(matches)

    return schedule

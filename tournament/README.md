# Tournament app

Runs a round on your own computer: schedule, live group table,
180s, checkouts, knockout and export to the website's CSV files. It isn't
part of the website build and is only reachable from this computer.

## Start

- **macOS:** double-click `start.command`.
- **Windows:** double-click `start.bat`.

The browser opens at http://127.0.0.1:8765. You need Node.js 22.12+ and
either [uv](https://docs.astral.sh/uv/) or Python 3.11+. The first start
downloads the packages, so it needs internet; later starts work offline.

## The interface

`web/` is a small Astro project that uses the website's styles, components and
avatars, so it follows the site's look. It is rebuilt at start when those
change; by hand: `npm run build:tournament` in the repository root. The Python
app in `app/` serves it and holds the round logic.

## A round

1. `git pull`, so earlier rounds and the round number are up to date.
2. **New round:** pick the players, boards and match lengths.
3. Enter each result on its board. 180s and checkouts have their own panel;
   enter them before the final's result, as a finished round locks them.
4. Semi-finals and final appear when the matches before them are done.
5. **Export**, check the changed files, then commit and push to `main`.
6. Optionally, **Delete from local database**. The exported round stays
   browsable, read from the files.

## Running the matches

- **Suggested Matches** (up to five) favours those who have played the fewest matches (then the
  order of the match table), and refills
  as matches start (some may then share a player, so you choose one). Pick
  a board to start on (the recommended one is in black) and the match moves
  **On the Boards**, where you enter its result.
- Any unplayed match can be started on any board from the **Matches** list
  (**Start**). Results are entered **On the Boards**; once played, a match can be
  corrected (**Edit**) or cleared (**×**) in the list. A match in play is never
  bumped: taken boards and busy players can't be picked. **Not playing** puts a
  started match back.
- Adding or removing a late or leaving player (**Manage Round**) reschedules the unplayed matches. A player who leaves has all their results
  deleted and drops out of the standings. Matches in play
  stay (group stage only).

## Deleting a round

- **Delete from local database** (after export) keeps the website files.
- **Delete round** removes it from the app and, if it was exported, also
  deletes its results file and takes its bonus points and 180s back out.
- The newest round can be deleted the same way from its history page.

## Good to know

- Every entry is saved at once to `data/tournament.db` (not in git), so
  closing the app loses nothing. A round in progress exists only on the
  computer it was started on.
- Export writes `public/results/<year>/roundN.csv`, the round's rows in
  `bonus_points.csv` and `career_180s` in `player_bio.csv`. Exporting again
  after a correction replaces the round and doesn't count 180s twice.
- Ranking: points (1 per win), leg difference, legs won, head-to-head. If
  players are still level, the app asks for the order and exports it to
  `public/results/tiebreaks.csv`.
- New players must first be added to `src/assets/players/player_bio.csv`.

## Tests

```sh
.venv/bin/pip install -r tournament/requirements-dev.txt
.venv/bin/python -m unittest discover -s tournament -t tournament
```

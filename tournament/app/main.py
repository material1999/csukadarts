"""
The local server: a JSON API plus the built Astro pages (tournament/web).
It only listens on this computer.
"""

import datetime
import mimetypes
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import (
    FileResponse, HTMLResponse, JSONResponse, PlainTextResponse)
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import core, repo, schedule

WEB_DIST = repo.APP_DIR.parent / "web" / "dist"

# Windows takes these from the registry, where .js is often plain text, and
# browsers then refuse to run the pages' scripts
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")

app = FastAPI(title="CsukaDarts tournament")
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"]
)
app.mount(
    "/_astro", StaticFiles(directory=WEB_DIST / "_astro", check_dir=False), "astro"
)


@app.middleware("http")
async def same_origin_only(request: Request, call_next):
    """Other websites open in the browser must not be able to change data."""
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD") and origin \
            and urlsplit(origin).netloc != request.headers.get("host"):
        return PlainTextResponse("Forbidden", status_code=403)
    return await call_next(request)


@app.exception_handler(core.RoundError)
def rule_broken(request: Request, error: core.RoundError):
    return JSONResponse({"error": str(error)}, status_code=400)


@app.exception_handler(OSError)
def file_problem(request: Request, error: OSError):
    return JSONResponse({"error": f"Could not write: {error}"}, status_code=500)


@app.exception_handler(KeyError)
@app.exception_handler(TypeError)
@app.exception_handler(ValueError)
def bad_request(request: Request, error: Exception):
    return JSONResponse({"error": "Fill in every field."}, status_code=400)


# -------------------------
# Pages
# -------------------------

def page(name, heading=None):
    path = WEB_DIST / name / "index.html"
    if not path.exists():
        return PlainTextResponse(
            "The interface is not built yet. Start the app with "
            "start.command or start.bat.", status_code=503)
    # always fetch the newest build
    headers = {"cache-control": "no-cache"}
    if heading is None:
        return FileResponse(path, headers=headers)
    # the header names the round from the start, not only once its data arrives
    html = path.read_text(encoding="utf-8").replace(">Round</h1>", f">{heading}</h1>")
    return HTMLResponse(html, headers=headers)


@app.get("/")
def index_page():
    return page("")


@app.get("/new")
def new_page():
    return page("new")


@app.get("/round/{round_id}")
def round_page(round_id: int):
    try:
        with core.connect() as db:
            row = core.get_round(db, round_id)
        heading = f"Round {row['number']} · {row['season']}"
    except core.RoundError:
        heading = None
    return page("round", heading)


@app.get("/history/{season}/{number}")
def history_page(season: int, number: int):
    return page("history", f"Round {number} · {season}")


# -------------------------
# Data
# -------------------------

@app.get("/api/state")
def state():
    today = datetime.date.today()
    with core.connect() as db:
        local = [
            {**dict(row), "finished": core.finished(db, row["id"])}
            for row in core.list_rounds(db)
        ]
        number = core.next_number(db, today.year)

    return {
        "players": repo.players(),
        "today": today.isoformat(),
        "nextNumber": number,
        "rounds": local,
        "past": [
            {"season": s, "number": n, "date": repo.round_date(s, n)}
            for s, n in repo.past_rounds()
        ],
    }


@app.get("/api/history/{season}/{number}")
def history(season: int, number: int):
    data = repo.past_round(season, number)
    if data is None:
        raise core.RoundError("This round does not exist.")
    return {
        "season": season, "number": number, "players": repo.players(),
        "newest": repo.past_rounds()[0] == (season, number), **data,
        "full": repo.full_table(season, number),
    }


@app.delete("/api/history/{season}/{number}")
def delete_history(season: int, number: int):
    with core.connect() as db:
        files, warnings = core.delete_past_round(db, season, number)
    return {"files": files, "warnings": warnings}


def snapshot(db, round_id):
    """Everything the round page shows."""
    round_row = core.get_round(db, round_id)
    entries = core.round_players(db, round_id)
    active = [r["player_id"] for r in entries if r["active"]]
    return {
        "round": dict(round_row),
        "names": repo.players(),
        "players": [r["player_id"] for r in entries],
        "active": active,
        "matches": core.matches(db, round_id),
        "live": core.live(db, round_id),
        "suggestions": core.suggestions(db, round_id),
        "openBoards": core.open_boards(db, round_id),
        "table": core.group_table(db, round_id),
        "full": core.full_table(db, round_id),
        "ties": [
            tie for tie in core.level_ties(db, round_id)
            if tie["position"] <= 6 and not tie["resolved"]
        ],
        "bonus": core.bonuses(db, round_id),
        "finished": core.finished(db, round_id),
        "exported": repo.round_date(
            round_row["season"], round_row["number"]
        ) == round_row["date"],
        "boardsUsed": schedule.active_boards(len(active), round_row["boards"]),
    }


@app.get("/api/rounds/{round_id}")
def show_round(round_id: int):
    with core.connect() as db:
        return snapshot(db, round_id)


@app.post("/api/rounds")
async def create(request: Request):
    data = await request.json()
    date = str(data["date"])
    with core.connect() as db:
        round_id = core.create_round(
            db,
            season=int(date[:4]),
            number=int(data["number"]),
            date=date,
            player_ids=list(data["players"]),
            boards=int(data["boards"]),
            group_legs=int(data["group_legs"]),
            semi_legs=int(data["semi_legs"]),
            final_legs=int(data["final_legs"]),
            bronze=bool(data.get("bronze")),
            bronze_legs=int(data["bronze_legs"]) if data.get("bronze_legs") else None,
        )
    return {"id": round_id}


def act(round_id, action, *args, **kwargs):
    """Run one change and return the new state of the round."""
    with core.connect() as db:
        core.get_round(db, round_id)
        action(db, round_id, *args, **kwargs)
        return snapshot(db, round_id)


@app.post("/api/rounds/{round_id}/matches/{match_id}/result")
async def result(request: Request, round_id: int, match_id: int):
    data = await request.json()
    return act(round_id, core.set_result, match_id, int(data["s1"]), int(data["s2"]))


@app.post("/api/rounds/{round_id}/matches/{match_id}/clear")
def clear(round_id: int, match_id: int):
    return act(round_id, core.clear_result, match_id)


@app.post("/api/rounds/{round_id}/matches/{match_id}/start")
async def start(request: Request, round_id: int, match_id: int):
    data = await request.json()
    return act(round_id, core.start_match, match_id, int(data["board"]))


@app.post("/api/rounds/{round_id}/matches/{match_id}/stop")
def stop(round_id: int, match_id: int):
    return act(round_id, core.stop_match, match_id)


@app.post("/api/rounds/{round_id}/180")
async def one80(request: Request, round_id: int):
    data = await request.json()
    action = core.remove_180 if data.get("undo") else core.add_180
    return act(round_id, action, data["player"])


@app.post("/api/rounds/{round_id}/checkouts")
async def checkout(request: Request, round_id: int):
    data = await request.json()
    return act(round_id, core.add_checkout, data["player"], int(data["value"]))


@app.delete("/api/rounds/{round_id}/checkouts/{bonus_id}")
def delete_checkout(round_id: int, bonus_id: int):
    return act(round_id, core.remove_checkout, bonus_id)


@app.post("/api/rounds/{round_id}/tie")
async def tie(request: Request, round_id: int):
    data = await request.json()
    ranks = {player: int(rank) for player, rank in data["ranks"].items()}
    return act(round_id, core.resolve_tie, ranks)


@app.post("/api/rounds/{round_id}/players")
async def players(request: Request, round_id: int):
    data = await request.json()
    return act(
        round_id, core.change_players,
        add=data.get("add"), remove=data.get("remove"),
    )


@app.post("/api/rounds/{round_id}/export")
def export(round_id: int):
    with core.connect() as db:
        files, warnings = core.export_round(db, round_id)
        return {**snapshot(db, round_id), "files": files, "warnings": warnings}


@app.delete("/api/rounds/{round_id}")
def delete(round_id: int, files: bool = False):
    """files=true also undoes the export; otherwise the files are kept."""
    if files:
        with core.connect() as db:
            changed, warnings = core.delete_round_and_files(db, round_id)
        return {"next": "/", "files": changed, "warnings": warnings}

    with core.connect() as db:
        row = core.get_round(db, round_id)
        core.delete_round(db, round_id)

    # an exported round is still there, in the files
    season, number = row["season"], row["number"]
    exported = repo.round_date(season, number) == row["date"]
    return {"next": f"/history/{season}/{number}" if exported else "/"}

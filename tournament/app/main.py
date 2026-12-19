"""The web interface. It only listens on this computer."""

import datetime
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import core, repo, schedule

app = FastAPI(title="CsukaDarts tournament")
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"]
)
app.mount("/static", StaticFiles(directory=repo.APP_DIR / "static"), "static")
templates = Jinja2Templates(directory=repo.APP_DIR / "templates")


@app.middleware("http")
async def same_origin_only(request: Request, call_next):
    """Other websites open in the browser must not be able to post here."""
    origin = request.headers.get("origin")
    if request.method == "POST" and origin \
            and urlsplit(origin).netloc != request.headers.get("host"):
        return PlainTextResponse("Forbidden", status_code=403)
    return await call_next(request)


def page(request, name, **context):
    names = repo.players()
    return templates.TemplateResponse(request, name, {
        "names": names,
        "name": lambda player: names.get(player, player),
        "error": request.query_params.get("error"),
        **context,
    })


def redirect(url, error=None):
    if error:
        url += f"?error={quote(str(error))}"
    return RedirectResponse(url, status_code=303)


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    with core.connect() as db:
        local = [
            {**dict(row), "finished": core.finished(db, row["id"])}
            for row in core.list_rounds(db)
        ]
    mine = {(r["season"], r["number"]) for r in local}
    past = {}
    for season, number in repo.past_rounds():
        if (season, number) not in mine:
            past.setdefault(season, []).append(
                (number, repo.round_date(season, number))
            )
    return page(request, "index.html", rounds=local, past=past)


@app.get("/history/{season}/{number}", response_class=HTMLResponse)
def history(request: Request, season: int, number: int):
    data = repo.past_round(season, number)
    if data is None:
        return redirect("/", "This round does not exist.")
    return page(request, "history.html", season=season, number=number, **data)


@app.get("/new", response_class=HTMLResponse)
def new_round(request: Request):
    today = datetime.date.today()
    with core.connect() as db:
        number = core.next_number(db, today.year)
    return page(request, "new.html", today=today.isoformat(), number=number)


@app.post("/new")
async def create(request: Request):
    form = await request.form()
    try:
        date = form.get("date", "")
        with core.connect() as db:
            round_id = core.create_round(
                db,
                season=int(date[:4]),
                number=int(form["number"]),
                date=date,
                player_ids=form.getlist("players"),
                boards=int(form["boards"]),
                group_legs=int(form["group_legs"]),
                semi_legs=int(form["semi_legs"]),
                final_legs=int(form["final_legs"]),
                bronze="bronze" in form,
                markers="markers" in form,
            )
    except (ValueError, KeyError) as error:
        return redirect("/new", error)
    return redirect(f"/round/{round_id}")


@app.get("/round/{round_id}", response_class=HTMLResponse)
def show_round(request: Request, round_id: int):
    try:
        with core.connect() as db:
            round_row = core.get_round(db, round_id)
            entries = core.round_players(db, round_id)
            all_matches = core.matches(db, round_id)
            context = dict(
                round=round_row,
                matches=all_matches,
                queue=core.queue(db, round_id),
                table=core.group_table(db, round_id),
                ties=[
                    tie for tie in core.level_ties(db, round_id)
                    if tie["position"] <= 6
                ],
                bonus=core.bonuses(db, round_id),
                finished=core.finished(db, round_id),
            )
    except core.RoundError as error:
        return redirect("/", error)

    in_round = [r["player_id"] for r in entries]
    active = [r["player_id"] for r in entries if r["active"]]
    group = [m for m in all_matches if m["phase"] == "group"]
    return page(
        request, "round.html",
        players=in_round,
        active=active,
        group_done=all(m["s1"] is not None for m in group),
        played=sum(m["s1"] is not None for m in group),
        total=len(group),
        knockout=[m for m in all_matches if m["phase"] != "group"],
        boards_used=schedule.active_boards(
            len(active), round_row["boards"], round_row["markers"]
        ),
        exported=repo.round_date(
            round_row["season"], round_row["number"]
        ) == round_row["date"],
        **context,
    )


def act(round_id, action, *args, **kwargs):
    """Run one change and go back to the round."""
    try:
        with core.connect() as db:
            core.get_round(db, round_id)
            action(db, round_id, *args, **kwargs)
    except core.RoundError as error:
        return redirect(f"/round/{round_id}", error)
    return redirect(f"/round/{round_id}")


@app.post("/round/{round_id}/match/{match_id}/result")
async def result(request: Request, round_id: int, match_id: int):
    form = await request.form()
    try:
        s1, s2 = (int(v) for v in form["score"].split("-"))
    except (KeyError, ValueError):
        return redirect(f"/round/{round_id}", "Choose a score.")
    return act(round_id, core.set_result, match_id, s1, s2)


@app.post("/round/{round_id}/match/{match_id}/clear")
def clear(round_id: int, match_id: int):
    return act(round_id, core.clear_result, match_id)


@app.post("/round/{round_id}/match/{match_id}/marker")
async def marker(request: Request, round_id: int, match_id: int):
    form = await request.form()
    return act(round_id, core.set_marker, match_id, form.get("marker", ""))


@app.post("/round/{round_id}/180")
async def one80(request: Request, round_id: int):
    form = await request.form()
    action = core.remove_180 if form.get("undo") else core.add_180
    return act(round_id, action, form.get("player") or form.get("undo"))


@app.post("/round/{round_id}/checkout")
async def checkout(request: Request, round_id: int):
    form = await request.form()
    try:
        value = int(form["value"])
    except (KeyError, ValueError):
        return redirect(f"/round/{round_id}", "Enter the checkout value.")
    return act(round_id, core.add_checkout, form.get("player"), value)


@app.post("/round/{round_id}/checkout/{bonus_id}/delete")
def delete_checkout(round_id: int, bonus_id: int):
    return act(round_id, core.remove_checkout, bonus_id)


@app.post("/round/{round_id}/tie")
async def tie(request: Request, round_id: int):
    form = await request.form()
    try:
        ranks = {
            key.removeprefix("rank_"): int(value)
            for key, value in form.items() if key.startswith("rank_")
        }
    except ValueError:
        return redirect(f"/round/{round_id}", "Choose a place for each player.")
    return act(round_id, core.resolve_tie, ranks)


@app.post("/round/{round_id}/players")
async def players(request: Request, round_id: int):
    form = await request.form()
    return act(
        round_id, core.change_players,
        add=form.get("add") or None, remove=form.get("remove") or None,
    )


@app.post("/round/{round_id}/export", response_class=HTMLResponse)
def export(request: Request, round_id: int):
    try:
        with core.connect() as db:
            round_row = core.get_round(db, round_id)
            files, warnings = core.export_round(db, round_id)
    except (core.RoundError, OSError) as error:
        return redirect(f"/round/{round_id}", error)
    return page(
        request, "exported.html",
        round=round_row, files=files, warnings=warnings,
    )


@app.post("/round/{round_id}/delete")
def delete(round_id: int):
    try:
        with core.connect() as db:
            round_row = core.get_round(db, round_id)
            core.delete_round(db, round_id)
    except core.RoundError as error:
        return redirect("/", error)

    # an exported round is still there, in the files
    season, number = round_row["season"], round_row["number"]
    if repo.round_date(season, number) == round_row["date"]:
        return redirect(f"/history/{season}/{number}")
    return redirect("/")

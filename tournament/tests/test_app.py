import json
import os
import shutil
import tempfile
import unittest
from collections import Counter
from itertools import combinations
from pathlib import Path

from fastapi.testclient import TestClient

from app import core, repo, schedule
from app.main import app

SOURCE = repo.PROJECT_ROOT


class ScheduleTest(unittest.TestCase):

    def test_every_size(self):
        for count in range(4, 15):
            for boards in (1, 2, 3, 4):
                with self.subTest(players=count, boards=boards):
                    self.check(count, boards)

    def check(self, count, boards):
        players = [f"p{i}" for i in range(count)]
        turns = schedule.generate(
            list(combinations(players, 2)), players, boards, seed=1)
        limit = schedule.active_boards(count, boards)
        played = Counter()
        board_use = {p: Counter() for p in players}

        for turn in turns:
            people = []
            self.assertLessEqual(len(turn), limit)
            self.assertEqual(len({m["board"] for m in turn}), len(turn))
            for m in turn:
                people += [m["p1"], m["p2"]]
                played[frozenset((m["p1"], m["p2"]))] += 1
                board_use[m["p1"]][m["board"]] += 1
                board_use[m["p2"]][m["board"]] += 1
            self.assertEqual(len(people), len(set(people)))

        self.assertEqual(len(played), count * (count - 1) // 2)
        self.assertEqual(set(played.values()), {1})
        for use in board_use.values():
            per_board = [use[b] for b in range(1, limit + 1)]
            # 4 players on 2 boards can't do better than 3-0 for someone
            allowed = 3 if count == 4 else 2
            self.assertLessEqual(max(per_board) - min(per_board), allowed, per_board)


class CopyOfRepo(unittest.TestCase):
    """Works on a copy of the data, never on the real files."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        shutil.copytree(SOURCE / "public" / "results", root / "public" / "results")
        bio = root / "src" / "assets" / "players"
        bio.mkdir(parents=True)
        shutil.copy(SOURCE / "src" / "assets" / "players" / "player_bio.csv", bio)
        os.environ["CSUKA_ROOT"] = str(root)
        os.environ["CSUKA_DB"] = str(root / "test.db")
        self.addCleanup(os.environ.pop, "CSUKA_ROOT")
        self.addCleanup(os.environ.pop, "CSUKA_DB")
        self.ids = list(repo.players())

    def new_round(self, db, count=6, **options):
        return core.create_round(
            db, 2030, 1, "2030-01-05", self.ids[:count], 2, seed=1, **options)

    def play(self, db, round_id, phase, pick=None):
        """The player listed first in player_bio.csv wins."""
        legs = {"group": 2, "semi": 3, "bronze": 3, "final": 4}[phase]
        for m in core.matches(db, round_id):
            if m["phase"] != phase or m["s1"] is not None:
                continue
            first = self.ids.index(m["p1"]) < self.ids.index(m["p2"])
            score = (legs, 0) if first else (0, legs)
            core.set_result(db, round_id, m["id"], *score)

    def career(self):
        return {r["player_id"]: r["career_180s"] for r in repo.read_rows(repo.bio_file())}


class RoundTest(CopyOfRepo):

    def test_bronze_match_length(self):
        with core.connect() as db:
            rid = self.new_round(db, bronze=True, bronze_legs=2)
            self.play(db, rid, "group")
            self.play(db, rid, "semi")
            bronze = next(m for m in core.matches(db, rid) if m["phase"] == "bronze")
            with self.assertRaises(core.RoundError):
                core.set_result(db, rid, bronze["id"], 3, 0)
            core.set_result(db, rid, bronze["id"], 2, 1)

    def test_database_from_the_version_with_markers(self):
        old = core.SCHEMA.replace(
            "    bronze INTEGER NOT NULL,\n",
            "    bronze INTEGER NOT NULL,\n    markers INTEGER NOT NULL,\n"
            "    self_marking INTEGER NOT NULL DEFAULT 0,\n",
        ).replace("    s2 INTEGER,\n", "    s2 INTEGER,\n    marker TEXT,\n")
        self.assertIn("marker TEXT", old)
        db = core.sqlite3.connect(core.database_path())
        db.executescript(old)
        db.close()
        with core.connect() as db:
            rid = self.new_round(db, count=4)
            for phase in ("group", "semi", "final"):
                self.play(db, rid, phase)
            self.assertTrue(core.finished(db, rid))
            self.assertNotIn("marker", core.matches(db, rid)[0])

    def test_full_round_and_export(self):
        a, b, c = self.ids[:3]
        before = self.career()
        bonus_before = repo.bonus_file().read_text()

        with core.connect() as db:
            rid = self.new_round(db, bronze=True)
            with self.assertRaises(core.RoundError):
                core.export_round(db, rid)
            self.play(db, rid, "group")
            semis = [(m["p1"], m["p2"]) for m in core.matches(db, rid) if m["phase"] == "semi"]
            self.assertEqual(semis, [(a, self.ids[3]), (b, c)])
            self.play(db, rid, "semi")
            self.play(db, rid, "bronze")
            core.add_180(db, rid, a)
            core.add_180(db, rid, a)
            core.add_checkout(db, rid, b, 80)
            core.add_checkout(db, rid, b, 108)
            core.add_checkout(db, rid, c, 108)
            self.play(db, rid, "final")
            number = core.get_round(db, rid)["number"]
            season = core.get_round(db, rid)["season"]
            before_export = core.full_table(db, rid)
            self.assertEqual(before_export[0]["#"], 1)
            core.export_round(db, rid)
            # the finished round has the same table before and after exporting
            self.assertEqual(repo.full_table(season, number), before_export)
            first = {p: p.read_text() for p in Path(repo.root()).rglob("*.csv")}
            core.export_round(db, rid)

        # exporting twice changes nothing
        for path, text in first.items():
            self.assertEqual(path.read_text(), text, path)

        self.assertEqual(int(self.career()[a]), int(before[a]) + 2)
        added = repo.bonus_file().read_text()
        self.assertTrue(added.startswith(bonus_before))
        self.assertEqual(added[len(bonus_before):].split(), [
            f"2030;1;{b};108", f"2030;1;{c};108",
            f"2030;1;{a};180", f"2030;1;{a};180",
        ])
        data = repo.past_round(2030, 1)
        self.assertEqual(len(data["matches"]), 15 + 2 + 1 + 1)
        self.assertEqual(data["matches"][-1]["phase"], "final")
        results = repo.utils.calculate_round_results(
            2030, 1, *self.website_data())
        self.assertEqual(results.iloc[0]["player_id"], a)

        # removing a 180 and exporting again takes it off the career total
        with core.connect() as db:
            final = core.matches(db, rid)[-1]
            core.clear_result(db, rid, final["id"])
            core.remove_180(db, rid, a)
            self.play(db, rid, "final")
            core.export_round(db, rid)
        self.assertEqual(int(self.career()[a]), int(before[a]) + 1)

    def website_data(self):
        frame = repo.pd.DataFrame(repo.read_rows(repo.round_file(2030, 1)))
        for column in ("year", "month", "day", "round", "player1_score", "player2_score"):
            frame[column] = frame[column].astype(int)
        return repo.utils.prepare_data(
            frame, repo.pd.read_csv(repo.bonus_file(), sep=";"))

    def test_level_players_need_a_decision(self):
        a, b, c, d = self.ids[:4]
        with core.connect() as db:
            rid = self.new_round(db, count=4)
            # a, b and c beat each other 2-0 and all beat d 2-0
            beats = {(a, b), (b, c), (c, a), (a, d), (b, d), (c, d)}
            for m in core.matches(db, rid):
                score = (2, 0) if (m["p1"], m["p2"]) in beats else (0, 2)
                core.set_result(db, rid, m["id"], *score)
            self.assertFalse([m for m in core.matches(db, rid) if m["phase"] == "semi"])
            core.resolve_tie(db, rid, {c: 1, a: 2, b: 3})
            self.assertEqual(
                [r["player_id"] for r in core.group_table(db, rid)], [c, a, b, d])
            semis = [(m["p1"], m["p2"]) for m in core.matches(db, rid) if m["phase"] == "semi"]
            self.assertEqual(semis, [(c, d), (a, b)])
            self.play(db, rid, "semi")
            self.play(db, rid, "final")
            core.export_round(db, rid)
        # the website ranks them the same way
        self.assertEqual(
            [r["player_id"] for r in repo.past_round(2030, 1)["table"]], [c, a, b, d])

    def test_corrections_and_player_changes(self):
        with core.connect() as db:
            rid = self.new_round(db)
            group = core.matches(db, rid)
            with self.assertRaises(core.RoundError):
                core.set_result(db, rid, group[0]["id"], 3, 0)
            core.set_result(db, rid, group[0]["id"], 2, 1)

            core.change_players(db, rid, add=self.ids[6], seed=1)
            self.assertEqual(len(core.matches(db, rid)), 21)
            core.change_players(db, rid, remove=self.ids[6], seed=1)
            self.assertEqual(len(core.matches(db, rid)), 15)
            self.assertEqual(sum(m["s1"] is not None for m in core.matches(db, rid)), 1)

            self.play(db, rid, "group")
            self.play(db, rid, "semi")
            self.play(db, rid, "final")
            with self.assertRaises(core.RoundError):
                core.clear_result(db, rid, group[0]["id"])
            final = core.matches(db, rid)[-1]
            core.clear_result(db, rid, final["id"])
            self.assertFalse(core.finished(db, rid))

    def start_all(self, db, rid):
        while True:
            ready = [m for m in core.suggestions(db, rid) if m["board"]]
            if not ready:
                return core.live(db, rid)
            core.start_match(db, rid, ready[0]["id"], ready[0]["board"])

    def assert_nobody_twice(self, matches):
        people = [p for m in matches for p in (m["p1"], m["p2"])]
        self.assertEqual(len(people), len(set(people)))

    def test_suggest_start_and_finish_a_whole_round(self):
        for count, boards in ((6, 3), (7, 3), (9, 3), (12, 2)):
            with self.subTest(players=count), core.connect() as db:
                rid = core.create_round(
                    db, 2030, count, "2030-01-05", self.ids[:count], boards, seed=1)
                self.assertFalse(core.live(db, rid))
                self.assertEqual(len(core.suggestions(db, rid)), boards)
                while not core.finished(db, rid):
                    on_boards = self.start_all(db, rid)
                    self.assertTrue(on_boards)
                    self.assert_nobody_twice(on_boards)
                    done = on_boards[-1]
                    legs = {"group": 2, "semi": 3, "final": 4}[done["phase"]]
                    core.set_result(db, rid, done["id"], legs, 0)
                    playing = core._playing(core.live(db, rid))
                    for m in core.suggestions(db, rid):
                        self.assertFalse({m["p1"], m["p2"]} & playing)

    def test_fewest_matches_are_suggested_first(self):
        with core.connect() as db:
            rid = self.new_round(db, count=9)
            while not all(m["s1"] is not None for m in core.matches(db, rid)
                          if m["phase"] == "group"):
                first = core.suggestions(db, rid)[0]
                games = core._games(core.matches(db, rid))
                left = [m for m in core.matches(db, rid)
                        if m["phase"] == "group" and m["s1"] is None]
                self.assertEqual(
                    games[first["p1"]] + games[first["p2"]],
                    min(games[m["p1"]] + games[m["p2"]] for m in left))
                # any free board can be chosen, not just the recommended one
                board = core.open_boards(db, rid)[-1]
                core.start_match(db, rid, first["id"], board)
                core.set_result(db, rid, first["id"], 2, 0)

    def test_start_rules_and_stop(self):
        with core.connect() as db:
            rid = self.new_round(db, count=8)
            first, second = core.suggestions(db, rid)[:2]
            core.start_match(db, rid, first["id"], first["board"])
            with self.assertRaises(core.RoundError):
                core.start_match(db, rid, second["id"], first["board"])
            with self.assertRaises(core.RoundError):
                core.start_match(db, rid, first["id"], second["board"])
            core.stop_match(db, rid, first["id"])
            self.assertFalse(core.live(db, rid))

    def test_matches_in_play_cannot_be_bumped(self):
        with core.connect() as db:
            rid = self.new_round(db, count=8)
            first = core.suggestions(db, rid)[0]
            core.start_match(db, rid, first["id"], 1)
            others = [m for m in core.matches(db, rid) if m["id"] != first["id"]]
            shares = next(
                m for m in others if first["p1"] in (m["p1"], m["p2"]))
            apart = next(
                m for m in others
                if not {first["p1"], first["p2"]} & {m["p1"], m["p2"]})
            before = core.matches(db, rid)
            for match_id, board in ((shares["id"], 2), (apart["id"], 1)):
                with self.assertRaises(core.RoundError):
                    core.start_match(db, rid, match_id, board)
            self.assertEqual(core.matches(db, rid), before)
            core.start_match(db, rid, apart["id"], 2)

    def test_a_new_suggestion_replaces_a_started_match(self):
        with core.connect() as db:
            rid = core.create_round(
                db, 2030, 1, "2030-01-05", self.ids[:7], 3, seed=1)
            for board in (1, 2, 3):
                first = core.suggestions(db, rid)[0]
                core.start_match(db, rid, first["id"], board)
                after = core.suggestions(db, rid)
                playing = core._playing(core.live(db, rid))
                startable = [
                    m for m in core.matches(db, rid)
                    if not {m["p1"], m["p2"]} & playing]
                self.assertEqual(len(after), min(3, len(startable)))
                for m in after:
                    self.assertFalse({m["p1"], m["p2"]} & playing)
            # all boards taken: the last player has nobody to play
            self.assertEqual(core.suggestions(db, rid), [])

    def test_level_players_are_listed_by_family_name(self):
        with core.connect() as db:
            rid = self.new_round(db, count=8)
            names = core.repo.players()
            listed = [names[r["player_id"]] for r in core.group_table(db, rid)]
            self.assertEqual(listed, sorted(listed, key=core._family_name_key))

            # results still come first
            match = core.matches(db, rid)[0]
            core.set_result(db, rid, match["id"], 2, 0)
            table = core.group_table(db, rid)
            self.assertEqual(table[0]["player_id"], match["p1"])
            self.assertEqual(table[-1]["player_id"], match["p2"])
            middle = [names[r["player_id"]] for r in table[1:-1]]
            self.assertEqual(middle, sorted(middle, key=core._family_name_key))

    def test_full_table_matches_the_website(self):
        generated = core.repo.results_dir() / "generated" / "results.json"
        if not generated.exists():
            generated = Path(__file__).resolve().parents[2] / "public/results/generated/results.json"
        website = json.loads(generated.read_text())
        compared = 0
        for season, number in core.repo.past_rounds():
            expected = website.get(str(season), {}).get(str(number))
            if not expected:
                continue
            compared += 1
            table = core.repo.full_table(season, number)
            season_after = {r["player_id"]: r for r in expected["season_after"]}
            self.assertEqual(
                [{k: row[k] for k in expected["results"][0]} for row in table],
                expected["results"], (season, number))
            for row in table:
                after = season_after[row["player_id"]]
                self.assertEqual(row["season_position"], after["#"])
                self.assertEqual(row["season_move"], after["move"])
        self.assertGreater(compared, 5)

    def test_bonuses_are_locked_once_the_round_is_finished(self):
        with core.connect() as db:
            rid = self.new_round(db, count=4)
            player, other = self.ids[:2]
            core.add_180(db, rid, player)
            core.add_checkout(db, rid, player, 90)
            for phase in ("group", "semi", "final"):
                self.play(db, rid, phase)
            before = core.bonuses(db, rid)
            for change, *args in (
                    (core.add_180, other), (core.remove_180, player),
                    (core.add_checkout, other, 120),
                    (core.remove_checkout, before["checkouts"][0]["id"])):
                with self.assertRaises(core.RoundError):
                    change(db, rid, *args)
            self.assertEqual(core.bonuses(db, rid), before)

    def test_a_checkout_must_reach_the_highest(self):
        with core.connect() as db:
            rid = self.new_round(db, count=4)
            a, b = self.ids[:2]
            core.add_checkout(db, rid, a, 90)
            with self.assertRaises(core.RoundError):
                core.add_checkout(db, rid, b, 89)
            core.add_checkout(db, rid, b, 90)
            core.add_checkout(db, rid, b, 121)
            self.assertEqual(
                [c["value"] for c in core.bonuses(db, rid)["checkouts"]], [90, 90, 121])

    def test_leaving_deletes_every_result(self):
        with core.connect() as db:
            rid = self.new_round(db, count=6)
            leaver, stayer = self.ids[:2]
            for m in core.matches(db, rid):
                if leaver in (m["p1"], m["p2"]):
                    core.set_result(db, rid, m["id"], *(
                        (2, 0) if m["p1"] == leaver else (0, 2)))
            core.add_180(db, rid, leaver)
            core.change_players(db, rid, remove=leaver, seed=1)

            self.assertEqual(len(core.matches(db, rid)), 10)
            self.assertFalse([
                m for m in core.matches(db, rid) if leaver in (m["p1"], m["p2"])])
            table = core.group_table(db, rid)
            self.assertNotIn(leaver, [r["player_id"] for r in table])
            self.assertEqual({r["matches_played"] for r in table}, {0})
            self.assertEqual(core.bonuses(db, rid)["one80s"], {leaver: 1})

            for phase in ("group", "semi", "final"):
                self.play(db, rid, phase)
            self.assertNotIn(
                leaver, [r["player_id"] for r in core.full_table(db, rid)])
            core.export_round(db, rid)
        data = repo.past_round(2030, 1)
        self.assertNotIn(
            leaver, [p for m in data["matches"] for p in (m["p1"], m["p2"])])

    def test_skip_suggests_another_match(self):
        with core.connect() as db:
            rid = self.new_round(db, count=9)
            board = core.suggestions(db, rid)[0]["board"]
            seen = []
            for _ in range(5):
                suggested = {m["board"]: m for m in core.suggestions(db, rid)}
                seen.append(suggested[board]["id"])
                core.skip_match(db, rid, seen[-1])
                self.assert_nobody_twice(core.suggestions(db, rid))
            self.assertEqual(len(set(seen)), len(seen))
            self.assertEqual(len(core.matches(db, rid)), 36)

    def test_skip_with_nobody_else_free(self):
        with core.connect() as db:
            rid = self.new_round(db)
            core.change_players(db, rid, add=self.ids[6], seed=1)
            core.change_players(db, rid, remove=self.ids[6], seed=1)
            rid = core.create_round(
                db, 2030, 2, "2030-01-05", self.ids[:4], 2, seed=1)
            first, second = core.suggestions(db, rid)
            core.start_match(db, rid, first["id"], first["board"])
            before = core.matches(db, rid)
            with self.assertRaises(core.RoundError):
                core.skip_match(db, rid, second["id"])
            self.assertEqual(core.matches(db, rid), before)

    def test_matches_in_play_stay_when_players_change(self):
        with core.connect() as db:
            rid = self.new_round(db, count=9)
            before = {m["id"]: m for m in self.start_all(db, rid)}
            core.change_players(db, rid, add=self.ids[9], seed=2)
            self.assertEqual({m["id"] for m in core.live(db, rid)}, set(before))

            leaving = next(iter(before.values()))["p1"]
            core.change_players(db, rid, remove=leaving, seed=3)
            stayed = {i for i, m in before.items() if leaving not in (m["p1"], m["p2"])}
            self.assertEqual({m["id"] for m in core.live(db, rid)}, stayed)
            pairs = [frozenset((m["p1"], m["p2"])) for m in core.matches(db, rid)]
            self.assertEqual(len(pairs), len(set(pairs)))
            self.assertFalse([
                m for m in core.matches(db, rid)
                if m["s1"] is None and leaving in (m["p1"], m["p2"])])


class WebTest(CopyOfRepo):

    def setUp(self):
        super().setUp()
        self.client = TestClient(app, base_url="http://127.0.0.1")

    def create(self):
        return self.client.post("/api/rounds", json={
            "players": self.ids[:6], "date": "2030-01-05", "number": 1,
            "boards": 2, "group_legs": 2, "semi_legs": 3,
            "final_legs": 4,
        }).json()["id"]

    def test_api(self):
        client = self.client
        self.assertEqual(client.get("/api/history/2026/7").json()["number"], 7)
        rid = self.create()
        url = f"/api/rounds/{rid}"
        match = client.get(url).json()["matches"][0]
        state = client.post(
            f"{url}/matches/{match['id']}/result", json={"s1": 2, "s2": 1}).json()
        self.assertEqual(sum(m["s1"] is not None for m in state["matches"]), 1)
        client.post(f"{url}/180", json={"player": self.ids[0]})
        state = client.post(
            f"{url}/checkouts", json={"player": self.ids[1], "value": 99}).json()
        self.assertEqual(state["bonus"]["one80s"], {self.ids[0]: 1})
        self.assertEqual(state["bonus"]["highest"], 99)

        wrong = client.post(
            f"{url}/matches/{match['id']}/result", json={"s1": 3, "s2": 0})
        self.assertEqual(wrong.status_code, 400)
        self.assertIn("exactly 2 legs", wrong.json()["error"])
        self.assertEqual(client.post("/api/rounds", json={}).status_code, 400)

        blocked = client.delete(url, headers={"origin": "http://evil.example"})
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(
            client.get("/api/state", headers={"host": "evil.example"}).status_code, 400)

    def files(self):
        root = Path(repo.root())
        return {p.relative_to(root): p.read_bytes() for p in root.rglob("*.csv")}

    def finish_and_export(self):
        rid = self.create()
        with core.connect() as db:
            for phase in ("group", "semi"):
                self.play(db, rid, phase)
            core.add_180(db, rid, self.ids[0])
            core.add_180(db, rid, self.ids[0])
            core.add_checkout(db, rid, self.ids[1], 90)
            self.play(db, rid, "final")
        self.client.post(f"/api/rounds/{rid}/export")
        return rid

    def test_full_delete_restores_the_files(self):
        before = self.files()
        rid = self.finish_and_export()
        self.assertNotEqual(self.files(), before)
        self.client.delete(f"/api/rounds/{rid}?files=true")
        self.assertEqual(self.files(), before)
        self.assertEqual(self.client.get("/api/state").json()["rounds"], [])

    def test_delete_from_history(self):
        before = self.files()
        rid = self.finish_and_export()
        self.client.delete(f"/api/rounds/{rid}")
        self.assertEqual(
            self.client.delete("/api/history/2026/7").status_code, 400)
        self.assertTrue(self.client.get("/api/history/2030/1").json()["newest"])
        self.assertEqual(
            self.client.delete("/api/history/2030/1").status_code, 200)
        self.assertEqual(self.files(), before)

    def test_delete_after_export(self):
        rid = self.create()
        with core.connect() as db:
            for phase in ("group", "semi", "final"):
                self.play(db, rid, phase)
        self.assertFalse(self.client.get(f"/api/rounds/{rid}").json()["exported"])
        state = self.client.post(f"/api/rounds/{rid}/export").json()
        self.assertTrue(state["exported"])
        self.assertIn("public/results/2030/round1.csv",
                      [f.replace("\\", "/") for f in state["files"]])

        response = self.client.delete(f"/api/rounds/{rid}").json()
        self.assertEqual(response["next"], "/history/2030/1")
        after = self.client.get("/api/state").json()
        self.assertEqual(after["rounds"], [])
        self.assertIn(
            {"season": 2030, "number": 1, "date": "2030-01-05"}, after["past"])


if __name__ == "__main__":
    unittest.main()

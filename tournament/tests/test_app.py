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
                for markers in (True, False):
                    with self.subTest(players=count, boards=boards, markers=markers):
                        self.check(count, boards, markers)

    def check(self, count, boards, markers):
        players = [f"p{i}" for i in range(count)]
        turns = schedule.generate(
            list(combinations(players, 2)), players, boards, markers, seed=1)
        limit = schedule.active_boards(count, boards, markers)
        played = Counter()
        board_use = {p: Counter() for p in players}
        marking = Counter({p: 0 for p in players})

        for turn in turns:
            people = []
            self.assertLessEqual(len(turn), limit)
            self.assertEqual(len({m["board"] for m in turn}), len(turn))
            for m in turn:
                people += [m["p1"], m["p2"]]
                played[frozenset((m["p1"], m["p2"]))] += 1
                board_use[m["p1"]][m["board"]] += 1
                board_use[m["p2"]][m["board"]] += 1
                self.assertEqual(m["marker"] is not None, markers)
                if markers:
                    people.append(m["marker"])
                    marking[m["marker"]] += 1
            self.assertEqual(len(people), len(set(people)))

        self.assertEqual(len(played), count * (count - 1) // 2)
        self.assertEqual(set(played.values()), {1})
        for use in board_use.values():
            per_board = [use[b] for b in range(1, limit + 1)]
            # 4 players on 2 boards can't do better than 3-0 for someone
            allowed = 3 if count == 4 else 2
            self.assertLessEqual(max(per_board) - min(per_board), allowed, per_board)
        if markers:
            self.assertLessEqual(max(marking.values()) - min(marking.values()), 2)


    def test_self_marking(self):
        for count in range(4, 13):
            for boards in (2, 3, 4):
                with self.subTest(players=count, boards=boards):
                    players = [f"p{i}" for i in range(count)]
                    turns = schedule.generate(
                        list(combinations(players, 2)), players, boards,
                        seed=1, self_marking=True)
                    self.assertEqual(
                        max(map(len, turns)), min(boards, count // 2))
                    for turn in turns:
                        people = [p for m in turn for p in (m["p1"], m["p2"], m["marker"]) if p]
                        self.assertEqual(len(people), len(set(people)))
                        # every free player that can mark does
                        self.assertEqual(
                            sum(m["marker"] is not None for m in turn),
                            min(len(turn), count - 2 * len(turn)))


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

    def test_self_marked_round_and_old_database(self):
        # a database from before the setting existed gets the column
        old = core.SCHEMA
        for column in ("self_marking", "bronze_legs"):
            old = old.replace(f"    {column} INTEGER NOT NULL DEFAULT 0,\n", "")
        db = core.sqlite3.connect(core.database_path())
        db.executescript(old)
        db.close()
        with core.connect() as db:
            rid = self.new_round(db, count=4, self_marking=True)
            self.assertEqual({m["board"] for m in core.matches(db, rid)}, {1, 2})
            for phase in ("group", "semi", "final"):
                self.play(db, rid, phase)
            self.assertTrue(core.finished(db, rid))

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
            self.play(db, rid, "final")
            core.add_180(db, rid, a)
            core.add_180(db, rid, a)
            core.add_checkout(db, rid, b, 80)
            core.add_checkout(db, rid, b, 108)
            core.add_checkout(db, rid, c, 108)
            core.export_round(db, rid)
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
            core.remove_180(db, rid, a)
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

    def test_queue_never_uses_a_person_twice(self):
        with core.connect() as db:
            rid = self.new_round(db, count=9)
            while entries := core.queue(db, rid):
                ready = [e["match"] for e in entries if not e["waiting_for"]]
                self.assertTrue(ready)
                people = [p for m in ready for p in (m["p1"], m["p2"], m["marker"]) if p]
                self.assertEqual(len(people), len(set(people)))
                core.set_result(db, rid, ready[-1]["id"], 2, 0)
                if all(m["s1"] is not None for m in core.matches(db, rid) if m["phase"] == "group"):
                    break


class WebTest(CopyOfRepo):

    def setUp(self):
        super().setUp()
        self.client = TestClient(app, base_url="http://127.0.0.1")

    def create(self):
        return self.client.post("/api/rounds", json={
            "players": self.ids[:6], "date": "2030-01-05", "number": 1,
            "boards": 2, "group_legs": 2, "semi_legs": 3,
            "final_legs": 4, "markers": True,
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
            for phase in ("group", "semi", "final"):
                self.play(db, rid, phase)
            core.add_180(db, rid, self.ids[0])
            core.add_180(db, rid, self.ids[0])
            core.add_checkout(db, rid, self.ids[1], 90)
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

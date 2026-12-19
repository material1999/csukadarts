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

    def test_delete_after_export(self):
        client = TestClient(app, base_url="http://127.0.0.1")
        with core.connect() as db:
            rid = self.new_round(db)
            for phase in ("group", "semi", "final"):
                self.play(db, rid, phase)
        label = "Delete from local database"
        self.assertNotIn(label, client.get(f"/round/{rid}").text)
        self.assertIn(label, client.post(f"/round/{rid}/export").text)
        self.assertIn(label, client.get(f"/round/{rid}").text)

        response = client.post(f"/round/{rid}/delete")
        self.assertIn("/history/2030/1", str(response.url))
        with core.connect() as db:
            self.assertEqual(core.list_rounds(db), [])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 0)
        self.assertIn('href="/history/2030/1"', client.get("/").text)

    def test_pages_and_forms(self):
        client = TestClient(app, base_url="http://127.0.0.1")
        for url in ("/", "/new", "/history/2026/7", "/static/style.css"):
            self.assertEqual(client.get(url).status_code, 200, url)

        response = client.post("/new", data={
            "players": self.ids[:6], "date": "2030-01-05", "number": "1",
            "boards": "2", "group_legs": "2", "semi_legs": "3",
            "final_legs": "4", "markers": "on",
        })
        url = str(response.url)
        self.assertIn("/round/1", url)
        self.assertEqual(response.status_code, 200)

        with core.connect() as db:
            match = core.matches(db, 1)[0]
        client.post(f"/round/1/match/{match['id']}/result", data={"score": "2-1"})
        client.post("/round/1/180", data={"player": self.ids[0]})
        client.post("/round/1/checkout", data={"player": self.ids[1], "value": "99"})
        text = client.get("/round/1").text
        self.assertIn("group matches 1/15", text)
        self.assertIn("× 1", text)
        self.assertIn("99", text)

        blocked = client.post("/round/1/delete", headers={"origin": "http://evil.example"})
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(client.get("/", headers={"host": "evil.example"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()

import json, os, sys, tempfile, threading, time, unittest
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["TZ"] = "Europe/Paris"
sys.path.insert(0, str(Path(__file__).parent.parent / "app"))
import schedule as s
import server

TZ = ZoneInfo("Europe/Paris")
at = lambda *a: int(datetime(*a, tzinfo=TZ).timestamp())
hm = lambda t: datetime.fromtimestamp(t, TZ).strftime("%H:%M")
SET = server.defaults()["settings"]
day = lambda lo, hi, customs=(), cache={}, done={}: s.build(SET, customs, cache, done, lo, hi)


class Horaires(unittest.TestCase):
    def test_reset_20h_comme_dans_le_jeu(self):
        items = day(at(2026, 12, 27, 0), at(2026, 12, 27, 23, 59))
        hours = lambda cat: sorted(hm(i["end"]) for i in items if i["cat"] == cat and i["end"] <= at(2026, 12, 27, 23, 59))
        self.assertEqual(hours("arena"), ["14:00"])   # capture du jeu
        self.assertEqual(hours("fleet"), ["15:00"])   # capture du jeu
        self.assertEqual(hours("quests"), ["20:00"])  # capture du jeu
        self.assertEqual(hours("shops"), ["02:00", "08:00", "14:00", "20:00"])
        self.assertEqual(hours("energy"), ["08:00", "14:00", "17:00"])
        self.assertEqual(hours("fleetshop"), ["08:00", "14:00", "17:00"])

    def test_changement_d_heure(self):
        items = day(at(2027, 3, 27, 12), at(2027, 3, 29, 23))
        self.assertEqual({hm(i["end"]) for i in items if i["cat"] == "quests"}, {"20:00"})

    def test_reset_du_profil(self):
        self.assertEqual(s.reset_from_offset(300, at(2026, 12, 26, 12), TZ), "20:00")

    def test_grande_arene(self):
        start = at(2026, 12, 1, 23)
        g = list(s.gac_items(start, start + 27 * s.DAY))
        self.assertEqual(len(g), 28)
        self.assertEqual((g[2]["start"] - start) // s.DAY, 2)  # attaque 1 : jeudi pour un début mardi
        self.assertEqual(g[6]["end"], g[7]["start"])

    def test_tickets(self):
        now = at(2026, 12, 26, 12)
        for n, auto in ((340, False), (600, True)):
            t = [i for i in day(now, now + s.DAY, cache={"guild": {"reset": now + 3600, "tickets": n}}) if i["cat"] == "tickets"]
            self.assertEqual((t[0]["end"], t[0]["done"], t[0]["note"]), (now + 3600, auto, f"{n} sur 600"))
            self.assertEqual((t[1]["note"], t[1]["done"]), ("", False))

    def test_rappels_personnalises(self):
        now = at(2026, 12, 26, 12)
        c = [{"id": "a", "title": "GT", "cat": "tw", "kind": "once", "start": now - 20 * s.DAY, "end": now - 19 * s.DAY, "repeatDays": 7},
             {"id": "b", "title": "H", "kind": "hours", "every": 5, "anchor": now - 7 * 3600},
             {"id": "c", "title": "L", "kind": "weekly", "time": "09:00", "weekdays": [0]}]
        items = [i for i in day(now, now + 7 * s.DAY, c) if i.get("custom")]
        self.assertEqual([i["end"] for i in items if i["custom"] == "a"], [now + 2 * s.DAY, now + 9 * s.DAY][:len([i for i in items if i["custom"] == "a"])])
        self.assertEqual(min(i["end"] for i in items if i["custom"] == "b"), now + 3 * 3600)
        self.assertEqual([datetime.fromtimestamp(i["end"], TZ).weekday() for i in items if i["custom"] == "c"], [0])

    def test_defis_regroupes(self):
        now = at(2026, 12, 27, 12)
        ev = lambda i, end: {"id": i, "type": 1, "name": i, "start": now - 3600, "end": end}
        events = [ev("challenge_XP", now + 7200), ev("challenge_EQUIPMENT_STRENGTH", now + 7200), ev("challenge_CREDIT", now + 9 * 3600), ev("GALACTIC_CHALLENGE_1", now + 7200)]
        items = day(now, now + s.DAY, cache={"events": events})
        found = [i for i in items if i["cat"] == "challenges"]
        self.assertEqual([(i["end"], i["note"]) for i in found], [(now + 7200, "2 défis, sim multiple"), (now + 9 * 3600, "challenge_CREDIT")])
        self.assertEqual([i["title"] for i in items if i["cat"] == "events"], ["GALACTIC_CHALLENGE_1"])
        done = day(now, now + s.DAY, cache={"events": events}, done={found[0]["id"]: now})
        self.assertEqual([i["done"] for i in done if i["cat"] == "challenges"], [True, False])

    def test_defis_de_la_capture(self):
        now = at(2026, 12, 27, 10)
        names = ["Chasseur de primes", "Défi d'équipement TAC", "Défi droïdes d'entraînement", "Défi matériaux de capacité", "Défi équipement AGI",
                 "Défi équipement VIG", "Matériaux de capacité de vaisseau", "Événement Récompenses doublées !"]
        events = [{"id": f"x{n}", "type": 1, "name": t, "start": now - 3600, "end": at(2026, 12, 28, 1)} for n, t in enumerate(names)]
        items = day(now, now + s.DAY, cache={"events": events})
        self.assertEqual([i["note"] for i in items if i["cat"] == "challenges"], ["7 défis, sim multiple"])
        self.assertEqual([i["title"] for i in items if i["cat"] == "events"], [names[-1]])

    def test_nettoyage_des_noms(self):
        self.assertEqual(s.clean("LE MANDALORIEN\\n[c][FFC891]Voyage[-][/c]"), "LE MANDALORIEN · Voyage")


class Ntfy(BaseHTTPRequestHandler):
    got, fail = [], False
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(500 if Ntfy.fail else 200); self.end_headers()
        if not Ntfy.fail: Ntfy.got.append(body)
    def log_message(self, *a): pass


class Envoi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = HTTPServer(("127.0.0.1", 0), Ntfy)
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()

    def setUp(self):
        Ntfy.got.clear(); Ntfy.fail = False
        server.state = server.defaults()
        server.state["settings"]["ntfy"]["server"] = f"http://127.0.0.1:{self.http.server_port}"
        for r in server.state["settings"]["rules"].values(): r["on"] = False

    def run_between(self, lo, hi, step=30):
        server.state["tick"] = lo
        for t in range(lo + step, hi + 1, step): server.tick(t)

    def rule(self, cat, **kw): server.state["settings"]["rules"][cat].update(on=True, **kw)

    def test_une_seule_fois_au_bon_moment(self):
        self.rule("quests")
        self.run_between(at(2026, 12, 27, 17, 50), at(2026, 12, 27, 18, 30))
        self.assertEqual([m["message"] for m in Ntfy.got], ["Quêtes du jour : fin dans 2 h (Quêtes et activités quotidiennes)"])

    def test_fait_coupe_le_rappel(self):
        self.rule("quests")
        now = at(2026, 12, 27, 17, 50)
        server.state["done"][f"quests@{at(2026, 12, 27, 20)}"] = now
        self.run_between(now, now + 3600)
        self.assertEqual(Ntfy.got, [])

    def test_groupe(self):
        self.rule("shops"); self.rule("energy")
        self.run_between(at(2026, 12, 27, 13, 55), at(2026, 12, 27, 14, 5))
        self.assertEqual(len(Ntfy.got), 1)
        self.assertEqual(len(Ntfy.got[0]["message"].splitlines()), 2)

    def test_silence_puis_resume(self):
        end = at(2026, 12, 28, 9)
        server.state["customs"] = [{"id": "r", "title": "Raid", "cat": "raid", "kind": "once", "start": end - 3 * s.DAY, "end": end, "leads": [360]}]
        self.rule("raid"); self.rule("shops")  # les magasins de 2 h ne doivent pas revenir au réveil
        self.run_between(at(2026, 12, 28, 1), at(2026, 12, 28, 7, 40), 60)
        self.assertEqual([m["message"] for m in Ntfy.got], ["Raid : fin dans 1 h 30"])

    def test_important_passe_le_silence(self):
        self.rule("shops", loud=True)
        self.run_between(at(2026, 12, 28, 1, 55), at(2026, 12, 28, 2, 5))
        self.assertEqual(Ntfy.got[0]["priority"], 4)

    def test_nouvel_essai(self):
        self.rule("shops"); Ntfy.fail = True
        self.run_between(at(2026, 12, 27, 13, 58), at(2026, 12, 27, 14, 2))
        Ntfy.fail = False
        server.tick(at(2026, 12, 27, 14, 3))
        self.assertEqual(len(Ntfy.got), 1)

    def test_premier_demarrage_sans_rafale(self):
        for c in s.RULES: self.rule(c)
        server.state["tick"] = 0
        server.tick(at(2026, 12, 27, 16, 11))
        self.assertEqual(Ntfy.got, [])

    def test_jeton_non_divulgue(self):
        server.set_settings({"ntfy": {"server": "https://a.fr", "topic": "x", "token": "secret"}})
        self.assertNotIn("secret", json.dumps(server.view()))
        server.set_settings({"ntfy": {"server": "https://b.fr", "topic": "x"}})
        self.assertEqual(server.state["settings"]["ntfy"]["token"], "")

    def test_comlink_pas_encore_pret(self):
        old, server.COMLINK = server.COMLINK, "http://127.0.0.1:1"
        os.environ["ALLY_CODE"] = "123456789"
        try:
            server.refresh()
        finally:
            server.COMLINK = old
        self.assertIn("pas encore prêt", server.state["cache"]["error"])
        self.assertEqual(server.state["cache"]["at"], 0)


if __name__ == "__main__":
    unittest.main()

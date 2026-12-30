import json, os, sys, tempfile, threading, time, unittest
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["TZ"] = "Europe/Paris"
sys.path.insert(0, str(Path(__file__).parent.parent / "app"))
import mods as m
import schedule as s
import skills as k
import swaps as w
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
                 "Défi équipement VIG", "Matériaux de capacité de vaisseau", "Droïdes de renforcement de vaisseau", "Matériaux de construction de vaisseau", "Événement Récompenses doublées !"]
        events = [{"id": f"x{n}", "type": 1, "name": t, "start": now - 3600, "end": at(2026, 12, 28, 1)} for n, t in enumerate(names)]
        items = day(now, now + s.DAY, cache={"events": events})
        self.assertEqual([i["note"] for i in items if i["cat"] == "challenges"], ["9 défis, sim multiple"])
        self.assertEqual([i["title"] for i in items if i["cat"] == "events"], [names[-1]])

    def test_conquete_sans_case(self):
        now = at(2026, 12, 27, 11)
        ev = lambda i, name: {"id": i, "type": 1, "name": name, "start": now - s.DAY, "end": now + 5 * s.DAY}
        events = [ev("a", "Conquête"), ev("b", "Événement Récompenses doublées !"), ev("c", "Coven des ombres")]
        done = {f"ev-{e['id']}@{e['end']}": now for e in events}  # une conquête déjà cochée revient dans « En cours »
        found = {i["title"]: (i["ongoing"], i["done"]) for i in day(now, now + s.DAY, cache={"events": events}, done=done) if i["cat"] == "events"}
        self.assertEqual(found, {"Conquête": (True, False), "Événement Récompenses doublées !": (True, False), "Coven des ombres": (False, True)})

    def test_evenement_de_personnage_a_refaire_chaque_jour(self):
        start, end = at(2026, 12, 29, 20), at(2027, 1, 5, 20)
        event = {"id": "EVENT_MARQUEE_X", "type": 1, "name": "X", "start": start, "end": end}
        found = [i for i in day(at(2026, 12, 28), end, cache={"events": [event]}) if i["cat"] == "events"]
        self.assertEqual([i["start"] for i in found], [start + n * s.DAY for n in range(7)])
        self.assertEqual(found[-1]["end"], end)
        starts = [a for i in found for a in s.due([i], s.RULES, i["start"] - 60, i["start"])]
        self.assertEqual(len(starts), 1)  # annoncé une fois, rappelé chaque jour
        self.assertEqual(sum(len(s.due([i], s.RULES, i["end"] - 7260, i["end"] - 7200)) for i in found), 7)
        late = {**event, "start": start - 3600, "end": end - 3600}
        self.assertEqual([i["end"] - i["start"] for i in s.marquee_items(late, 1200, TZ)][:2], [3600, s.DAY])

    def test_grande_arene_de_la_capture(self):
        now, start = at(2026, 12, 30, 10, 7), at(2026, 12, 29, 23)
        for event in ({"id": "CHAMPIONSHIPS_GRAND_ARENA_GA2_EVENT_SEASON_87", "type": "10"}, {"id": "X", "type": 3}):
            event = {**event, "name": "SEASON_87_EVENT_NAME" if event["type"] == "10" else s.readable("SEASON_87_EVENT_NAME"), "start": start, "end": start + 22 * s.DAY}
            items = day(now, start + 30 * s.DAY, cache={"events": [event]})
            found = [i for i in items if i["cat"] == "gac"]
            self.assertEqual([i for i in items if i["cat"] == "events"], [])
            self.assertEqual(len(found), 21)  # trois semaines de sept étapes
            self.assertEqual((found[0]["title"], found[0]["end"], found[1]["title"]), ("Grande Arène : inscription", at(2026, 12, 30, 23), "Grande Arène : défense, manche 1"))
            self.assertEqual(found[-1]["end"], start + 21 * s.DAY)

    def test_grande_arene_une_seule_piste(self):
        start = at(2026, 12, 29, 23)
        events = [{"id": "CHAMPIONSHIPS_X", "type": 10, "name": "GA", "start": start + s.DAY, "end": start + 22 * s.DAY},
                  {"id": "SAISON", "type": 3, "name": "SEASON_87_EVENT_NAME", "start": start, "end": start + 22 * s.DAY},
                  {"id": "CHAMPIONSHIPS_Y", "type": 10, "name": "GA", "start": start + 28 * s.DAY, "end": start + 50 * s.DAY}]
        found = [i for i in s.event_items(events, 1200, TZ)]
        self.assertEqual([i["start"] for i in found], [start + n * s.DAY for n in [*range(21), *range(28, 49)]])
        self.assertEqual(found[0]["title"], "Grande Arène : inscription")

    def test_nettoyage_des_noms(self):
        self.assertEqual(s.clean("LE MANDALORIEN\\n[c][FFC891]Voyage[-][/c]"), "LE MANDALORIEN · Voyage")


class Phases(unittest.TestCase):
    NOW = at(2026, 12, 27, 10, 36)
    def tb(self, **kw): return {"id": "t", "title": "Bataille de territoire", "cat": "tb", "kind": "phases", "phase": 4, "count": 6, "hours": 24, "end": at(2026, 12, 27, 19), "leads": None, **kw}

    def test_phases_suivantes(self):
        found = [i for i in day(self.NOW, self.NOW + 8 * s.DAY, [self.tb()]) if i["cat"] == "tb"]
        self.assertEqual([i["title"][-13:] for i in found], ["phase 4 sur 6", "phase 5 sur 6", "phase 6 sur 6"])
        self.assertEqual([i["end"] for i in found], [at(2026, 12, 27 + n, 19) for n in range(3)])
        self.assertEqual(found[0]["end"], found[1]["start"])

    def test_guerre_et_geonosis(self):
        war = self.tb(cat="tw", title="Guerre de territoire", phase=1, count=3)
        self.assertEqual([i["title"].split(" : ")[1] for i in s.custom_items([war], TZ, self.NOW, self.NOW + s.DAY)], ["inscription", "défense", "attaque"])
        found = [i["end"] for i in s.custom_items([war], TZ, self.NOW, self.NOW + s.DAY)]
        self.assertEqual([b - a for a, b in zip(found, found[1:])], [23 * 3600, 24 * 3600])
        self.assertEqual(s.finish(war), found[-1])
        self.assertEqual(s.finish(self.tb(phase=1, count=4, hours=36)) - at(2026, 12, 27, 19), 3 * 36 * 3600)

    def test_saisie_controlee(self):
        now = int(time.time()); server.state = server.defaults()
        good = {"title": "B", "cat": "tb", "kind": "phases", "phase": 6, "count": 6, "hours": 24, "end": now + 8 * 3600}
        server.set_custom(good); self.assertEqual(len(server.state["customs"]), 1)
        for bad in ({"phase": 7}, {"count": 5}, {"end": now + 30 * 3600}, {"cat": "raid"}, {"end": now - 5}):
            with self.assertRaises(ValueError): server.set_custom({**good, **bad})

    def test_anciens_reglages_completes(self):
        old = server.defaults(); old["settings"]["rules"]["tb"] = {"on": True, "leads": [60], "start": False, "loud": False}
        server.STATE.write_text(json.dumps(old))
        rule = server.load()["settings"]["rules"]["tb"]; server.STATE.unlink()
        self.assertEqual((rule["leads"], rule["ask"]), ([60], True))


def raw(kind="451", tier=1, level=15, speed=0, rolls=1, primary=49, extra=(), tries=0):
    """Module au format de Comlink."""
    stat = lambda i, v: {"unitStatId": i, "statValueDecimal": str(int(v * 10000)), "unscaledDecimalValue": str(int(v * 10**8))}
    second = ([{"stat": stat(5, speed), "statRolls": rolls}] if speed else []) + [{"stat": stat(i, v), "statRolls": n} for i, v, n in extra]
    return {"definitionId": kind, "tier": tier, "level": level, "rerolledCount": tries, "primaryStat": {"stat": stat(primary, 0.0588)}, "secondaryStat": second}


def unit(mods, ident="VADER", gear=13, relic=9, level=85):
    return {"definitionId": ident + ":SEVEN_STAR", "currentLevel": level, "currentTier": gear, "relic": {"currentTier": relic}, "equippedStatMod": mods}


class Modules(unittest.TestCase):
    def step(self, gear=13, **kw):
        return m.upgrade(m.read_mod(raw(**kw)), gear)

    def test_lecture(self):
        mod = m.read_mod(raw("463", 4, speed=17, rolls=4, extra=[(48, 0.0592, 2)]))
        self.assertEqual((mod["set"], mod["dots"], mod["slot"], mod["tier"]), (4, 6, 3, 4))
        self.assertEqual(mod["stats"], [[5, 17, 4], [48, 5.92, 2]])

    def test_personnages_retenus(self):
        ship = {**unit([]), "relic": None}
        roster = m.read_roster([unit([]), ship, unit([], "BB8", level=40)])
        self.assertEqual([(c["id"], c["relic"]) for c in roster], [("VADER", 7)])

    def test_seuils_du_guide(self):
        table = {1: (4, 5), 2: (5, 7), 3: (5, 9), 4: (5, 12), 5: (9, 15)}
        for tier, (low, high) in table.items():
            got = [m.verdict(tier, v) for v in range(32)]
            self.assertEqual((got.count("sell"), got.index("upgrade")), (low + 1, high))

    def test_ameliorer(self):
        self.assertEqual(self.step(tier=3, speed=9), ("slice", "Améliorer en violet"))
        self.assertEqual(self.step(tier=3, speed=9, level=12), ("slice", "Monter au niveau 15, puis améliorer en violet"))
        self.assertIsNone(self.step(tier=3, speed=8))
        self.assertEqual(self.step(tier=5, speed=15), ("slice", "Passer en Type VI"))
        self.assertIsNone(self.step(tier=5, speed=15, gear=11))

    def test_calibrer(self):
        kw = dict(kind="461", tier=5, speed=19, extra=[(48, 0.05, 4), (42, 10, 1), (18, 0.04, 2)])
        self.assertEqual(self.step(rolls=4, **kw), ("reroll", "Calibrer : ténacité (2 tirages)"))
        self.assertIsNone(self.step(rolls=5, **kw))
        self.assertIsNone(self.step(rolls=4, tries=3, **kw))

    def test_points_faibles(self):
        mods = [raw("451", speed=15, tier=5), raw("452", primary=48), raw("453", tier=5, speed=6, level=12), raw("444", speed=9), raw("155", speed=12, tier=4, level=12)]
        found = m.problems(m.read_roster([unit(mods)])[0])
        self.assertEqual([(slot, text) for _, slot, text in found], [
            (2, "attaque au lieu de vitesse"), (3, "vitesse 6, trop basse"), (4, "seulement 4 points"), (5, "niveau 12, à monter à 15"),
            (6, "aucun module"), (0, "Ensemble Santé incomplet : 1 module sur 2")])

    def test_favoris(self):
        server.state = server.defaults()
        server.act("/api/favorite", {"id": "VADER", "on": True}); server.act("/api/favorite", {"id": "VADER", "on": True})
        self.assertEqual(server.view()["favorites"], ["VADER"])
        server.act("/api/favorite", {"id": "VADER", "on": False}); self.assertEqual(server.state["favorites"], [])

    def test_noms_relus_seulement_si_nouveau(self):
        calls, old = [], server.comlink
        server.comlink = lambda path, body, timeout=0: calls.append(path) or {"latestGamedataVersion": "1", "units": [{"baseId": "VADER", "nameKey": "UNIT_V_NAME_V2"}]}
        try:
            keys = server.unit_keys(["VADER", "NEUF"], {"unitKeys": {}, "legends": None})
            self.assertEqual(keys[0], {"VADER": "UNIT_V_NAME_V2", "NEUF": "UNIT_NEUF_NAME"})
            calls.clear(); server.unit_keys(["VADER"], {"unitKeys": keys[0], "legends": keys[1]}); self.assertEqual(calls, [])
        finally:
            server.comlink = old


class Notes(unittest.TestCase):
    def test_exemples_du_site(self):
        for note, letter, slot, stats in (
                (24.7, "C", 3, [(1, 266), (56, 1.39), (5, 10), (28, 561)]), (38.0, "B", 5, [(42, 12), (55, 0.84), (28, 1392), (5, 15)]),
                (74.1, "SSS", 3, [(5, 26), (55, 3.04), (48, 4.02), (18, 4.47)]), (69.0, "SS", 3, [(41, 68), (55, 5.26), (42, 14), (5, 26)]),
                (45.0, "A", 2, [(17, 4.52), (28, 2355), (48, 5.16), (42, 24)]), (10.9, "D", 2, [(48, 0.94), (55, 0.67), (28, 798), (18, 1.99)]), (54.1, "A", 6, [(42, 21), (5, 20), (56, 3.67), (49, 9.3)]),
                (53.6, "A", 3, [(1, 820), (55, 1.24), (5, 22), (41, 86)]), (4.8, "D", 4, [(28, 531), (1, 580), (55, 1.24), (18, 2.21)])):
            got = m.grade({"slot": slot, "primary": 5 if slot == 2 else 49, "stats": [[stat, value, 1] for stat, value in stats]})
            self.assertEqual(got["letter"], letter); self.assertLess(abs(got["score"] - note), 5)


class Echanges(unittest.TestCase):
    """Un favori, une réserve sous l'équipement 12."""
    def roster(self, *units): return m.read_roster([{"currentRarity": 7, **u} for u in units])

    def full(self, speed, kind="4", dots="5", **kw):
        return [raw(kind + dots + str(slot), speed=0 if slot == 2 else speed, primary={2: 5, 4: 16, 5: 55, 6: 48}.get(slot, 49), **kw) for slot in range(1, 7)]

    def moves(self, found): return {(c["id"], v["from"], v["slot"]) for c in found["swaps"] for v in c["moves"]}

    def test_un_de_vitesse_suffit_mais_pas_zero(self):
        mine, same = self.full(10), self.full(10)
        better = self.full(10); better[0] = raw("451", speed=11)
        self.assertEqual(self.moves(w.advise(self.roster(unit(mine), unit(same, "PETIT", gear=8)), ["VADER"], {}, [])), set())
        self.assertEqual(self.moves(w.advise(self.roster(unit(mine), unit(better, "PETIT", gear=8)), ["VADER"], {}, [])), {("VADER", "PETIT", 1)})

    def test_reserve(self):
        strong = unit(self.full(20), "FORT", gear=13)
        r = self.roster(unit(self.full(10)), strong)
        self.assertEqual(len(self.moves(w.advise(r, ["VADER"], {}, []))), 5)  # tout non favori est dans la réserve ; la flèche n'apporte rien
        both = self.moves(w.advise(r, ["VADER", "FORT"], {}, []))  # le premier se sert chez le second, qui reprend les anciens
        self.assertEqual(both, {(a, b, slot) for a, b in (("VADER", "FORT"), ("FORT", "VADER")) for slot in (1, 3, 4, 5, 6)})
        self.assertEqual(self.moves(w.advise(r, ["FORT", "VADER"], {}, [])), set())

    def test_ensemble_actif_protege(self):
        mine, other = self.full(10), self.full(13, kind="8")
        r = self.roster(unit(mine), unit(other, "PETIT", gear=8))
        kept = w.advise(r, ["VADER"], {}, [])["swaps"][0]
        self.assertEqual((len(kept["moves"]), kept["lost"]), (2, []))

    def test_fleche_de_vitesse_avant_ensemble(self):
        mine = [x for x in self.full(10) if x["definitionId"] not in ("452", "456", "455")]
        attack = [raw("452", primary=48), raw("455", speed=1, primary=55)]
        r = self.roster(unit(mine), unit(attack, "A", gear=8), unit([raw("152", primary=5)], "B", gear=8))
        self.assertIn(("VADER", "B", 2), self.moves(w.advise(r, ["VADER"], {}, [])))

    def test_ou_mettre_un_type_vi(self):
        r = self.roster(unit(self.full(10), gear=11), unit(self.full(10), "GRAND", gear=12), unit(self.full(10), "AUTRE", gear=13), {**unit(self.full(1), "ETOILES", gear=13), "currentRarity": 6})
        mod = {"slot": 4, "set": 4, "dots": 6, "tier": 5, "level": 15, "primary": 16, "stats": [[5, 18, 1]]}
        found = w.place(r, ["VADER", "GRAND"], {}, [], mod)
        self.assertEqual(found["refused"], [{"id": "VADER", "why": "gear"}]); found = found["found"]
        self.assertEqual([x["id"] for x in found], ["GRAND", "AUTRE"])  # équipement 11 et 6 étoiles exclus, favori d'abord
        self.assertEqual(found[0]["gain"], 10)
        broken = w.place(r, ["GRAND"], {}, [], {**mod, "set": 1, "stats": [[5, 40, 1]]})["found"][0]
        self.assertEqual((broken["id"], broken["lost"]), ("GRAND", []))  # six modules Vitesse : l'ensemble tient à cinq
        self.assertEqual([x["id"] for x in w.place(r, ["GRAND"], {}, [], {**mod, "stats": [[5, 5, 1]]})["found"]], [])
        arrow = {**mod, "slot": 2, "primary": 5, "stats": []}
        self.assertEqual(w.place(r, ["GRAND"], {}, [], arrow)["found"][0]["gain"], 2)
        self.assertEqual(server.placement({"slot": ["4"], "speed": ["18"], "dots": ["6"]}), {"found": [], "refused": []})

    def test_ordre_du_joueur(self):
        star = self.full(5); star[0] = raw("451", speed=25)
        r = self.roster(unit(self.full(10), "PALPATINE", relic=9), unit(self.full(12), "REVAN", relic=5), unit(star, "PETIT", gear=8))
        for favorites in (["PALPATINE", "REVAN"], ["REVAN", "PALPATINE"]):
            self.assertIn((favorites[0], "PETIT", 1), self.moves(w.advise(r, favorites, {}, [])))
            mod = {"slot": 1, "set": 4, "dots": 5, "tier": 5, "level": 15, "primary": 49, "stats": [[5, 25, 1]]}
            self.assertEqual([x["id"] for x in w.place(r, favorites, {}, [], mod)["found"]][:2], favorites)  # priorité avant gain

    def test_inventaire_retenu(self):
        def tagged(mods, tag): return [{**x, "id": f"{tag}{k}"} for k, x in enumerate(mods)]
        good = tagged(self.full(10), "p"); good[0] = {**raw("451", speed=22), "id": "rapide"}
        hero = unit(tagged(self.full(10), "h"), "HEROS")
        before = self.roster(hero, unit(good, "PETIT", gear=8)); after = self.roster(hero, unit(good[1:], "PETIT", gear=8))
        loose = m.loosened(before, after, [])
        self.assertEqual([x["id"] for x in loose], ["rapide"])
        self.assertEqual([x["id"] for x in m.loosened(after, after, loose)], ["rapide"])  # retenu aux lectures suivantes
        swap = w.advise(after, ["HEROS"], {}, [], loose=loose)["swaps"][0]["moves"]
        self.assertEqual([(v["from"], v["mod"]["id"]) for v in swap], [("", "rapide")])
        self.assertEqual(self.moves(w.advise(after, ["HEROS"], {}, [])), set())  # sans mémoire, il serait perdu
        self.assertEqual(m.loosened(after, self.roster(unit([good[0]], "HEROS")), loose)[0]["id"] == "rapide", False)
        twin = [{**loose[0], "id": "b", "stats": [[5, 25, 1]]}, *loose]  # deux modules du même emplacement
        self.assertEqual([v["mod"]["id"] for v in w.advise(after, ["HEROS"], {}, [], loose=twin)["swaps"][0]["moves"]], ["b"])
        saved = server.roster
        try:
            server.roster = {"at": 1, "units": before, "loose": []}
            server.keep_roster(after); self.assertEqual([x["id"] for x in server.roster["loose"]], ["rapide"])
            with self.assertRaises(RuntimeError): server.keep_roster([])
            server.state = server.defaults(); server.act("/api/loose/delete", {"id": "rapide"}); self.assertEqual(server.roster["loose"], [])
        finally:
            server.roster = saved

    def test_vitesse_deja_au_maximum(self):
        stats = [(48, 1, 1), (55, 1, 1), (49, 1, 1)]
        step = lambda rolls, **kw: m.next_step(m.read_mod(raw("453", speed=22, rolls=rolls, extra=stats, **kw)), 13)
        self.assertEqual(step(5, tier=2)["kind"], "extra")
        self.assertEqual((step(3, tier=2)["kind"], step(3, tier=2)["odds"]), ("slice", 4))
        self.assertEqual(step(5, tier=5), {"kind": "slice", "text": "Passer en Type VI"})  # +1 de vitesse garanti

    def test_plan_complet(self):
        """Faire tous les échanges conseillés, dans l'ordre, ne doit en faire apparaître aucun autre."""
        import random
        dice = random.Random(5)
        def six(name): return [{**raw(f"{dice.choice([1, 4, 7])}5{s}", primary=5 if s == 2 else 48, speed=0 if s == 2 else dice.randint(0, 25)), "id": f"{name}{s}"} for s in range(1, 7)]
        r = self.roster(*(unit(six(f"n{k}-"), f"P{k}") for k in range(24)))
        fav, units, loose = [f"P{k}" for k in range(8)], r, []
        for n, f in enumerate(fav):
            plan = w.advise(units, fav, {}, [], loose=loose)["swaps"]
            self.assertFalse({x["id"] for x in plan} & set(fav[:n]))  # un personnage terminé n'est jamais rouvert
            mine = next((x for x in plan if x["id"] == f), None)
            if mine:
                units, loose = m.swap(units, loose, f, [v["mod"]["id"] for v in mine["moves"]])
        self.assertEqual(w.advise(units, fav, {}, [], loose=loose)["swaps"], [])

    def test_ensembles_complets(self):
        two = lambda speed: [raw(f"{k}5{s}", speed=0 if s == 2 else speed, primary={2: 5, 4: 16, 5: 55, 6: 48}.get(s, 49)) for s, k in enumerate((1, 1, 3, 3, 7, 7), 1)]  # Santé, Défense, Pouvoir
        r = self.roster(unit(two(3), "HEROS"), unit(self.full(14), "VITE", gear=8), unit(two(12), "AUTRE", gear=8))
        def after(**kw):
            now = {x["slot"]: x for x in r[0]["mods"]}
            for v in w.advise(r, ["HEROS"], {}, [], **kw)["swaps"][0]["moves"]: now[v["slot"]] = v["mod"]
            return w.count_sets(now.values())
        self.assertEqual(w.in_sets(after(full=True)), 6)
        self.assertGreaterEqual(after(full=True)[3], 4)  # l'ensemble a changé pour Vitesse
        self.assertEqual(w.in_sets((1, 0, 0, 5, 0, 0, 0, 0)), 4)

    def test_comparaison_kyber(self):
        meta = {}
        for _ in range(10): w.tally(meta, [unit(self.full(20), "HEROS")])
        s = w.summary("HEROS", meta)
        self.assertEqual((s["combos"], s["primary"][2], s["speed"]), ([([4], 100)], [(5, 100)], 100))
        poor = [raw(f"{k}5{x}", speed=0 if x == 2 else 15, primary={2: 5, 4: 16, 5: 55, 6: 48}.get(x, 49)) for x, k in enumerate((1, 1, 3, 3, 7, 7), 1)]
        far = w.advise(self.roster(unit(poor, "HEROS")), ["HEROS"], meta, [])["kyber"]["HEROS"]["want"]
        self.assertEqual(far, {"set": 4, "possible": False})  # aucun module Vitesse disponible
        near = w.advise(self.roster(unit(poor, "HEROS"), unit(self.full(8), "PETIT", gear=8)), ["HEROS"], meta, [])["kyber"]["HEROS"]
        self.assertTrue("want" not in near or sum(near["want"]["diff"].values()) <= 1)
        self.assertNotIn("want", w.advise(self.roster(unit(self.full(10), "HEROS")), ["HEROS"], meta, [])["kyber"]["HEROS"])

    def test_reglage_ensembles(self):
        server.state = {**server.defaults(), "fullSets": True}  # ancien réglage, coché d'office : ignoré
        self.assertFalse(server.view()["fullSets"])
        server.act("/api/sets", {"on": True}); self.assertTrue(server.view()["fullSets"])

    def test_a_trouver(self):
        extra = [(48, 1, 1), (55, 1, 1), (17, 1, 1)]
        mine = [raw(f"45{s}", tier=5, speed=0 if s == 2 else 20, primary={2: 5, 4: 16, 5: 55, 6: 48}.get(s, 49)) for s in (1, 2, 3, 4, 6)] + [raw("455", tier=5, speed=9, primary=55, extra=[(48, 2, 1), (56, 4, 1), (17, 4, 1)])]
        weak = raw("155", tier=2, speed=7, primary=55, extra=extra); bad = raw("155", tier=2, speed=3, primary=55, extra=extra)
        go = lambda *mods: w.advise(self.roster(unit(mine, "HEROS"), *(unit([x], f"R{k}", gear=8) for k, x in enumerate(mods))), ["HEROS"], {}, [])["hunt"]
        found = go(weak, bad)
        self.assertEqual([(h["id"], h["slot"], h["speed"]) for h in found], [("HEROS", 5, 9)])
        self.assertEqual((found[0]["try"]["from"], found[0]["try"]["odds"], found[0]["try"]["text"]), ("R0", 4, "Améliorer en bleu"))
        self.assertNotIn("try", go(bad)[0])  # trop lent pour valoir des matériaux
        self.assertEqual(w.advise(self.roster(unit(self.full(20), "HEROS")), ["HEROS"], {}, [])["hunt"], [])
        strike = self.full(20); strike[1] = raw("452", primary=48); meta = {}
        self.assertEqual([h["slot"] for h in w.advise(self.roster(unit(strike, "HEROS")), ["HEROS"], {}, [])["hunt"]], [2])
        for _ in range(10): w.tally(meta, [unit(strike, "HEROS")])
        self.assertEqual(w.advise(self.roster(unit(strike, "HEROS")), ["HEROS"], meta, [])["hunt"], [])  # flèche à attaque préférée

    def test_module_ameliore_pas_en_double(self):
        extra = [(48, 1, 1), (55, 2, 1), (17, 1, 1)]
        old = {**raw("451", tier=2, speed=12, rolls=3, extra=extra), "id": "x"}
        up = {**raw("451", tier=3, speed=16, rolls=4, extra=extra), "id": "nouveau"}  # même module, autre identifiant
        other = {**raw("451", tier=3, speed=9, rolls=2, extra=extra), "id": "autre"}
        go = lambda new: m.loosened(self.roster(unit([old], "UN")), self.roster(unit([new], "UN")), [], 5)
        self.assertEqual(go(up), [])
        self.assertEqual([(x["id"], x["last"]) for x in go(other)], [("x", {"on": "UN", "at": 5})])
        ghost = go(other)
        self.assertEqual(m.loosened([], self.roster(unit([up], "UN")), ghost), [])  # les doublons déjà retenus disparaissent aussi

    def test_echange_fait(self):
        tag = lambda mods, name: [{**x, "id": f"{name}{k}"} for k, x in enumerate(mods, 1)]
        r = self.roster(unit(tag(self.full(10), "a"), "UN"), unit(tag(self.full(8), "b"), "DEUX"), unit(tag(self.full(20), "c"), "PETIT", gear=8))
        units, loose = m.swap(r, [], "UN", ["c1", "c3"])
        ids = {c["id"]: [x["id"] for x in c["mods"]] for c in units}
        self.assertEqual(ids["UN"], ["c1", "a2", "c3", "a4", "a5", "a6"]); self.assertEqual(ids["PETIT"], ["c2", "c4", "c5", "c6"])
        self.assertEqual({x["id"] for x in loose}, {"a1", "a3"})
        units, loose = m.swap(units, loose, "DEUX", ["a1"])  # l'ancien module du premier va au suivant
        self.assertEqual({x["id"] for x in loose}, {"a3", "b1"}); self.assertEqual(units[1]["mods"][0]["id"], "a1")
        for to, mods in (("UN", ["inconnu"]), ("PERSONNE", ["a1"])):
            with self.assertRaises(ValueError): m.swap(units, loose, to, mods)

    def test_classement_conseille(self):
        use = lambda speed, arrow, sets, n=100: {"n": n, "speed": speed * n, "primary": {"2": {"5": round(arrow * n)}}, "sets": {"4": round(sets * n)}, "rolls": {}}
        meta = {"REVAN": use(110, 0.95, 0.9), "SOLDAT": use(70, 0.3, 0.1), "GLREY": use(60, 1, 0), "RARE": use(150, 1, 1, n=3)}
        chars = [unit(self.full(5), "SOLDAT", relic=9), unit(self.full(5), "RARE", relic=9), unit(self.full(5), "REVAN", relic=0), unit(self.full(5), "GLREY", relic=1)]
        r = self.roster(*chars)
        self.assertEqual(w.demand("REVAN", meta), 152)
        self.assertIsNone(w.demand("RARE", meta))
        self.assertEqual(w.automatic(r, ["SOLDAT", "RARE", "REVAN", "GLREY"], [], meta), ["GLREY", "REVAN", "SOLDAT", "RARE"])
        self.assertEqual(w.automatic(r, ["REVAN", "SOLDAT"], [], {}), ["SOLDAT", "REVAN"])  # avant la première lecture : relique
        saved = server.usage, server.roster
        try:
            server.state, server.usage, server.roster = server.defaults(), {"at": 1, "players": 250, "units": meta}, {"at": 1, "units": r}
            for i in ("SOLDAT", "REVAN", "GLREY"): server.act("/api/favorite", {"id": i, "on": True})
            self.assertEqual(server.favorites(), ["GLREY", "REVAN", "SOLDAT"])
            server.act("/api/order", {"ids": ["SOLDAT", "GLREY", "REVAN"]}); self.assertEqual(server.favorites(), ["SOLDAT", "GLREY", "REVAN"])  # le choix du joueur prime
            self.assertEqual([x["id"] for x in server.ranking()["list"]], ["GLREY", "REVAN", "SOLDAT"])
            server.act("/api/order", {}); self.assertEqual(server.favorites(), ["GLREY", "REVAN", "SOLDAT"])
        finally:
            server.usage, server.roster = saved

    def test_objectif(self):
        tough, fast = self.full(10), self.full(10)
        tough[0], fast[0] = raw("451", speed=10), raw("451", speed=14)
        tough[0]["secondaryStat"].append({"stat": {"unitStatId": 55, "statValueDecimal": "1000"}, "statRolls": 5})
        r = self.roster(unit(self.full(5), "HEROS"), unit(tough, "SOLIDE", gear=8), unit(fast, "RAPIDE", gear=8))
        for goal, source in (("speed", "RAPIDE"), ("tank", "SOLIDE")):
            self.assertIn(("HEROS", source, 1), self.moves(w.advise(r, ["HEROS"], {}, [], goals={"HEROS": goal})))
        server.state = server.defaults()
        server.act("/api/goal", {"id": "HEROS", "goal": "tank"}); self.assertEqual(server.state["goals"], {"HEROS": "tank"})
        server.act("/api/goal", {"id": "HEROS", "goal": ""}); self.assertEqual(server.state["goals"], {})

    def named(self, *units):
        team = self.roster(*units)
        for c in team:
            for x in c["mods"]:
                x["id"] = f"{c['id']}{x['slot']}"
        return team

    def test_equipe_terminee(self):
        team = self.named(unit(self.full(10)), unit([raw("451", speed=20, primary=48), *self.full(5)[1:]], "PETIT", gear=8))
        saved = server.roster, server.usage, {x: state for x, state in server.state.items() if x in ("favorites", "kept", "seen")}
        try:
            server.roster, server.usage = {"at": 1, "units": team, "loose": []}, {"at": 1, "players": 0, "units": {}}
            server.state.update(favorites=["VADER"], kept=[], seen={})
            self.assertTrue(server.exchanges()["swaps"])
            self.assertEqual(server.state["kept"], [])  # il reste des échanges
            server.act("/api/keep", {"on": True})
            self.assertEqual(server.exchanges()["swaps"], [])
            self.assertEqual([len(c["mods"]) for c in team], [6, 6])
            better = json.loads(json.dumps(team))
            better[1]["mods"][0]["level"] += 1
            server.roster = {**server.roster, "at": 2, "units": better}
            self.assertEqual([v["mod"]["id"] for x in server.exchanges()["swaps"] for v in x["moves"]], ["PETIT1"])  # module amélioré depuis
            hole = [{**team[0], "mods": team[0]["mods"][:5]}, team[1]]
            server.roster = {**server.roster, "at": 2, "units": hole}
            self.assertEqual([v["slot"] for x in server.exchanges()["swaps"] for v in x["moves"]], [6])  # emplacement vide à remplir
            server.roster = {**server.roster, "at": 3, "units": team}
            server.act("/api/keep", {"on": False})
            self.assertTrue(server.exchanges()["swaps"])
        finally:
            server.roster, server.usage = saved[:2]
            server.state.update(saved[2])

    def test_premier_termine_automatiquement(self):
        saved = server.roster, server.usage, {x: state for x, state in server.state.items() if x in ("favorites", "kept", "seen")}
        try:
            server.roster, server.usage = {"at": 1, "units": self.named(unit(self.full(10))), "loose": [], "swapped": 5}, {"at": 1, "players": 0, "units": {}}
            server.state.update(favorites=["VADER"], kept=[], seen={})
            server.exchanges()
            self.assertEqual(server.state["kept"], [])  # échange coché ici, pas encore confirmé par le jeu
            del server.roster["swapped"]
            server.exchanges()
            self.assertEqual((server.state["kept"], len(server.state["seen"])), (["VADER"], 6))
        finally:
            server.roster, server.usage = saved[:2]
            server.state.update(saved[2])

    def test_vignettes(self):
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen
        web = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler); threading.Thread(target=web.serve_forever, daemon=True).start()
        base, png = f"http://127.0.0.1:{web.server_port}", b"\x89PNG" + b"0" * 50
        send = lambda ident, data, kind="image/png": urlopen(Request(f"{base}/api/portrait?id={ident}", data, {"Content-Type": kind})).status
        try:
            self.assertEqual(send("VADER", png), 200)
            self.assertEqual(urlopen(base + "/portraits/VADER").read(), png)
            self.assertEqual(list(server.portraits()), ["VADER"])
            for ident, data, kind in (("..%2Fstate", png, "image/png"), ("", png, "image/png"), ("VADER", b"texte", "image/png"), ("VADER", png, "text/plain"), ("VADER", png + b"0" * 1_000_000, "image/png")):
                with self.assertRaises((HTTPError, OSError)): send(ident, data, kind)
            with self.assertRaises(HTTPError): urlopen(base + "/portraits/..%2Fstate.json")
            server.act("/api/portrait/delete", {"id": "VADER"}); self.assertEqual(server.portraits(), {})
        finally:
            web.shutdown(); web.server_close()

    def test_ordre_enregistre(self):
        server.state = server.defaults()
        for i in ("A", "B", "C"): server.act("/api/favorite", {"id": i, "on": True})
        server.act("/api/order", {"ids": ["C", "A", "B"]}); self.assertEqual(server.favorites(), ["C", "A", "B"])
        server.act("/api/favorite", {"id": "D", "on": True}); self.assertEqual(server.favorites()[-1], "D")
        with self.assertRaises(ValueError): server.act("/api/order", {"ids": ["C", "A"]})
        server.act("/api/order", {}); self.assertFalse(server.state["ordered"])

    def test_type_vi(self):
        r = self.roster(unit(self.full(10), gear=11), unit(self.full(25, dots="6"), "FORT", gear=13))
        self.assertEqual(self.moves(w.advise(r, ["VADER"], {}, [])), set())

    def test_entre_favoris_la_legende_passe_d_abord(self):
        r = self.roster(unit(self.full(20), "PETIT", relic=9), unit(self.full(5), "GLREY", relic=3))
        self.assertEqual(self.moves(w.advise(r, ["PETIT", "GLREY"], {}, [])), set())
        found = self.moves(w.advise(r, w.automatic(r, ["PETIT", "GLREY"], []), {}, []))
        self.assertIn(("GLREY", "PETIT", 1), found); self.assertIn(("PETIT", "GLREY", 1), found)

    def test_usages_changent_le_choix(self):
        top = self.full(20); top[3] = raw("454", speed=15, primary=53)
        meta = {}
        for _ in range(w.ENOUGH): w.tally(meta, [unit(top)])
        mine, other = self.full(10), self.full(1); other[3] = raw("454", speed=8, primary=53)
        r = self.roster(unit(mine), unit(other, "PETIT", gear=8))
        self.assertEqual(self.moves(w.advise(r, ["VADER"], {}, [])), set())
        self.assertEqual(self.moves(w.advise(r, ["VADER"], meta, [])), {("VADER", "PETIT", 4)})

    def test_meilleures_guildes_si_classement_vide(self):
        old = server.comlink
        answers = {"/getLeaderboard": {"player": []}, "/getGuildLeaderboard": {"leaderboard": [{"guild": [{"id": "g1"}]}]}, "/guild": {"guild": {"member": [{"playerId": f"m{n}"} for n in range(50)]}}}
        server.comlink = lambda path, body, timeout=0: answers[path]
        try:
            self.assertEqual(len(server.best_players(0)), 50)
            answers["/getLeaderboard"] = {"leaderboard": [{"player": [{"id": f"k{n}"} for n in range(50)]}]}
            self.assertEqual(server.best_players(0)[0], "k0")
        finally:
            server.comlink = old

    def test_lecture_des_meilleurs_joueurs(self):
        old, calls = server.comlink, []
        def fake(path, body, timeout=0):
            calls.append(path)
            return {"player": [{"id": f"p{body['payload']['division']}-{n}"} for n in range(6)]} if path == "/getLeaderboard" else {"rosterUnit": [unit(self.full(20))]}
        server.comlink = fake
        try:
            server.read_usage(pause=0)
            self.assertEqual((server.usage["players"], server.usage["units"]["VADER"]["n"], calls.count("/player")), (30, 30, 30))
            self.assertEqual(w.summary("VADER", server.usage["units"])["sets"], [(4, 100)])
            before = server.usage
            server.comlink = lambda path, body, timeout=0: {"player": [{"id": "x"}]}
            with self.assertRaises(RuntimeError): server.read_usage(pause=0)
            self.assertIs(server.usage, before)  # un échec garde les anciens usages
        finally:
            server.comlink = old


class Capacites(unittest.TestCase):
    flags = lambda self, *kinds: [{"requiredUnitLevel": 1}] * 6 + [{"requiredUnitLevel": 82, f"is{kind}Tier": True} for kind in kinds]
    def setUp(self):
        skills = [{"id": "a", "abilityReference": "A", "tier": self.flags("Zeta")}, {"id": "b", "abilityReference": "B", "tier": self.flags("Zeta", "Omicron"), "omicronMode": 9},
                  {"id": "gl", "abilityReference": "G", "tier": self.flags("Zeta")}, {"id": "c", "abilityReference": "C", "tier": self.flags()}]
        self.table = k.table(skills, [{"id": i, "nameKey": i, "tier": [{"upgradeDescKey": f"{i}{n}"} for n in range(8)]} for i in "ABCG"])
        self.words = {"en": {"A": "Boundless Ambition", "B": "Brute", "G": "Galactic Legend"}, "fr": {"A": "Ambition", "B": "Brute", "G": "Légende", "B7": "En Grande Arène"}}
    unit = lambda self, ident, skills, **more: {"id": ident, "skills": skills, "gear": 13, "relic": 5, "level": 85, "mods": [], **more}

    def test_zetas_et_omicrons_reperes(self):
        self.assertEqual(sorted(self.table), ["a", "b", "gl"])
        self.assertEqual((self.table["b"]["zeta"]["tier"], self.table["b"]["omicron"]["tier"], self.table["b"]["omicron"]["text"]), (6, 7, "B7"))

    def test_document_en_colonnes_et_en_lignes(self):
        columns = '"KYBER","","BESKAR",""\n"Rey - Galactic Legend (3)","","General Hux - Boundless Amibition",""\n'
        self.assertEqual(k.notes(columns), [["Rey", "Galactic Legend", 5, 3], ["General Hux", "Boundless Amibition", 4, 1]])
        rows = '"","GRAND ARENA","",""\n"KYBER","","","Savage Opress - Brute"\n"","","","Kleya - Always\n(TBD waiting for tests)"\n"BRONZIUM","","","BT-1 - X (2)"\n'
        self.assertEqual(k.notes(rows), [["Savage Opress", "Brute", 5, 1], ["Kleya", "Always", 5, 1], ["BT-1", "X", 1, 2]])

    def test_noms_approchants(self):
        owned = {("GLREY", "gl"): ("Rey", "Galactic Legend"), ("GLLEIA", "gl"): ("Leia Organa", "Galactic Legend"), ("HUX", "a"): ("General Hux", "Boundless Ambition"), ("DR", "x"): ("Doctor Aphra", "Droid Savant")}
        entries = [["Rey", "Galactic Legend", 5, 3], ["General Hux", "Boundless Amibition", 4, 1], ["Dr. Aphra", "Droid Savant", 3, 2]]
        self.assertEqual({key: v[0] for key, v in k.match(entries, owned).items()}, {("GLREY", "gl"): 5, ("HUX", "a"): 4, ("DR", "x"): 3})  # la capacité de Leia, absente du document, n'hérite pas de celle de Rey

    def test_ordre_conseille(self):
        units = [self.unit("HUX", {"a": 5}), self.unit("SAVAGE", {"b": 6}), self.unit("REY", {"gl": 6}), self.unit("LOW", {"a": 5}, level=60), self.unit("OUT", {"a": 5})]
        names = {"HUX": "General Hux", "SAVAGE": "Savage Opress", "REY": "Rey"}
        rated = {"zeta": [["General Hux", "Boundless Ambition", 4, 1]], "omicron": [["Savage Opress", "Brute", 5, 1]]}
        found = k.advise(units, ["REY", "HUX", "SAVAGE", "LOW"], self.table, rated, {"SAVAGE/b": {"7": 15, "6": 5}}, names, self.words)
        self.assertEqual([(x["unit"], x["team"], x["level"]) for x in found["zeta"]["list"]], [("HUX", True, 0), ("LOW", True, 82), ("OUT", False, 0)])
        self.assertEqual(found["zeta"]["done"], 2)  # Rey et Savage
        x, = found["omicron"]["list"]
        self.assertEqual((x["unit"], x["note"], x["used"], x["group"], x["zeta"], x["text"]), ("SAVAGE", 5, 75, "gac", False, "En Grande Arène"))
        before, = k.advise([self.unit("SAVAGE", {"b": 3})], [], self.table, {}, {}, names, self.words)["omicron"]["list"]
        self.assertEqual((before["zeta"], before["note"], before["steps"]), (True, None, 4))

    def test_usages(self):
        meta = {}
        for tier in (7, 0):
            k.tally(meta, [{"definitionId": "SAVAGE:SEVEN_STAR", "relic": {"currentTier": 3}, "skill": [{"id": "b", **({"tier": tier} if tier else {})}]}, {"definitionId": "SHIP:SEVEN_STAR", "skill": [{"id": "z", "tier": 7}]}])
        self.assertEqual(meta, {"SAVAGE/b": {"7": 1, "0": 1}})

    def test_lecture_et_pannes(self):
        calls, sheet = [], {"zeta": [["Rey", "Galactic Legend", 5, 1]], "omicron": []}
        def fake(path, body, timeout=90):
            calls.append(body.get("payload", {}).get("items") or path)
            if path == "/metadata":
                return {"latestGamedataVersion": "g", "latestLocalizationBundleVersion": "t"}
            if path == "/localization":
                language = body["payload"]["id"].split(":")[1]
                return {f"Loc_{language}.txt": f"A|[c]Nom {language}[/c]"}
            return {"4": {"skill": [{"id": "a", "abilityReference": "A", "tier": self.flags("Zeta")}]}, server.ABILITY: {"ability": [{"id": "A", "nameKey": "A", "tier": []}]}}[body["payload"]["items"]]
        old = server.comlink, server.read_notes, server.abilities
        try:
            server.comlink, server.read_notes = fake, sheet.get
            server.read_skills()
            self.assertEqual((server.abilities["words"]["fr"]["A"], server.abilities["notes"]["zeta"][0][0]), ("Nom FRE_FR", "Rey"))
            calls.clear()
            server.read_skills()
            self.assertEqual(calls, ["/metadata"])  # rien n'a changé : pas de lecture lourde
            def broken(kind): raise RuntimeError("document modifié")
            server.read_notes, server.abilities = broken, {**server.abilities, "notesAt": 0}
            with self.assertRaises(RuntimeError):
                server.read_skills()
            self.assertIn("document modifié", server.skills_error)
            self.assertEqual(server.abilities["notes"]["zeta"][0][0], "Rey")  # les notes précédentes restent
            self.assertTrue({"zeta", "omicron", "ready", "notesAt"} <= set(server.upgrades()))
        finally:
            server.comlink, server.read_notes, server.abilities = old
            server.skills_error = ""
            server.SKILLS.unlink(missing_ok=True)


class Ntfy(BaseHTTPRequestHandler):
    got, fail = [], False
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        fail = Ntfy.fail  # lu une seule fois : le test le change dès la réponse reçue
        if not fail: Ntfy.got.append(body)
        self.send_response(500 if fail else 200); self.end_headers()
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

    def event(self, ident, cat, end): return {"id": ident, "title": cat, "cat": cat, "kind": "once", "start": end - s.DAY, "end": end, "leads": []}

    def test_relance_une_fois_a_la_fin(self):
        end = at(2026, 12, 27, 19)
        server.state["customs"] = [{"id": "t", "title": "Bataille de territoire", "cat": "tb", "kind": "phases", "phase": 5, "count": 6, "hours": 24, "end": end - s.DAY, "leads": None}]
        self.rule("tb", leads=[180], start=True)
        self.run_between(end - s.DAY - 4 * 3600, end + 3600, 60)
        self.assertEqual([m["message"].split(" : ", 1)[1][:28] for m in Ntfy.got], ["phase 5 sur 6 : fin dans 3 h", "phase 6 sur 6 : c'est commen", "phase 6 sur 6 : fin dans 3 h", "terminé. Une guerre ou une b"])

    def test_pas_de_relance_si_deja_saisi_ou_coupee(self):
        end = at(2026, 12, 27, 19)
        server.state["customs"] = [self.event("a", "tb", end), self.event("b", "tw", end + s.DAY), self.event("r", "raid", end)]
        self.rule("tb"); self.rule("raid", ask=False)
        self.run_between(end - 600, end + 600)
        self.assertEqual(Ntfy.got, [])

    def test_relance_apres_le_bilan_de_la_guerre(self):
        end = at(2026, 12, 27, 19)
        server.state["customs"] = [self.event("a", "tw", end)]
        self.rule("tw")
        self.run_between(end - 600, end + 600); self.assertEqual(Ntfy.got, [])
        self.run_between(end + s.DAY - 600, end + s.DAY + 600); self.assertEqual(len(Ntfy.got), 1)

    def test_relance_de_nuit_au_reveil(self):
        end = at(2026, 12, 28, 2)
        server.state["customs"] = [self.event("r", "raid", end)]
        self.rule("raid")
        self.run_between(end - 600, at(2026, 12, 28, 7, 40), 60)
        self.assertEqual(len(Ntfy.got), 1); self.assertIn("nouveau raid", Ntfy.got[0]["message"])
        server.tick(end + 3 * s.DAY); self.assertEqual(server.state["customs"], [])

    def test_rappel_personnel_de_nuit_dans_le_resume(self):
        server.state["customs"] = [{"id": "n", "title": "Vérifier la guilde", "cat": "custom", "kind": "daily", "time": "06:00", "leads": [0]}]
        self.rule("custom")
        self.run_between(at(2026, 12, 28, 5, 50), at(2026, 12, 28, 7, 40), 60)
        self.assertEqual([m["message"] for m in Ntfy.got], ["Vérifier la guilde (prévu à 06:00)"])

    def test_silence_de_meme_heure_ne_coupe_rien(self):
        self.assertFalse(s.is_quiet({"on": True, "from": "08:00", "to": "08:00"}, at(2026, 12, 28, 12), TZ))

    def test_case_cochee_gardee_jusqu_a_la_fin(self):
        now = at(2026, 12, 28, 12)
        server.state["done"] = {f"ev-ere@{now + 60 * s.DAY}": now - 80 * s.DAY, f"quests@{now - 3 * s.DAY}": now}
        server.tick(now)
        self.assertEqual(list(server.state["done"]), [f"ev-ere@{now + 60 * s.DAY}"])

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

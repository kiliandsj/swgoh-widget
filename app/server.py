"""Serveur de l'application : lit Comlink, calcule les échéances, envoie les notifications ntfy."""
import json
import logging
import os
import re
import secrets
import signal
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import mods as m
import schedule as s
import skills as k
import swaps as w

COMLINK = os.environ.get("COMLINK_URL", "http://comlink:3000").rstrip("/")
DATA = Path(os.environ.get("DATA_DIR", "/data"))
WEB = Path(__file__).parent / "web"
STATE = DATA / "state.json"
ROSTER = DATA / "roster.json"  # à part : state.json est réécrit toutes les 30 s
USAGE = DATA / "usage.json"  # usages des meilleurs joueurs, relus chaque semaine
SKILLS = DATA / "skills.json"  # capacités du jeu et notes de la communauté
NOTES = "https://docs.google.com/spreadsheets/d/1DIM_122R5blIYnqzJkfb9PYVvNvD1Y52trDnjhTYz6o/gviz/tq?tqx=out:csv&sheet="
NOTE_TABS = {"zeta": "All%20Zetas%20Ranked", "omicron": "All%20Omicrons%20Ranked"}
REFRESH = 15 * 60
log = logging.getLogger("swgoh")
lock = threading.RLock()


def defaults():
    return {
        "settings": {"reset": "20:00", "tz": os.environ.get("TZ", "Europe/Paris"), "rules": json.loads(json.dumps(s.RULES)),
                     "quiet": {"on": True, "from": "23:00", "to": "07:30"},
                     "ntfy": {"server": "https://ntfy.sh", "topic": "swgoh-" + secrets.token_urlsafe(12).replace("_", "a").replace("-", "b"), "token": ""}},
        "customs": [], "favorites": [], "ordered": False, "goals": {}, "onlyFullSets": False, "kept": [], "seen": {}, "done": {}, "held": [], "outbox": [], "tick": 0,
        "cache": {"events": [], "guild": {}, "player": {}, "names": {}, "english": {}, "englishVersion": "", "unitKeys": {}, "legends": None, "version": "", "at": 0, "error": ""},
    }


def load():
    state = defaults()
    if STATE.exists():
        saved = json.loads(STATE.read_text())
        kept = saved["settings"].get("rules", {})
        rules = {cat: {**rule, **kept.get(cat, {})} for cat, rule in state["settings"]["rules"].items()}
        settings = {**state["settings"], **saved["settings"], "rules": rules}
        state = {**state, **saved, "settings": settings, "cache": {**state["cache"], **saved.get("cache", {})}}
    return state


def save():
    temp = STATE.with_suffix(".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False))
    temp.replace(STATE)


DATA.mkdir(parents=True, exist_ok=True)
state = load()
roster = json.loads(ROSTER.read_text()) if ROSTER.exists() else {"at": 0, "units": []}
roster.setdefault("loose", [])


# ---------- Comlink ----------
usage = json.loads(USAGE.read_text()) if USAGE.exists() else {"at": 0, "players": 0, "units": {}}
progress = {"read": 0, "total": 0, "error": ""}
read_now = threading.Event()
abilities = {"game": "", "texts": "", "table": {}, "words": {"fr": {}, "en": {}}, "notesAt": 0, "notes": {}, **(json.loads(SKILLS.read_text()) if SKILLS.exists() else {})}
skills_error = ""
skills_now = threading.Event()


def comlink(path, body, timeout=90):
    request = Request(COMLINK + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as error:
        raise RuntimeError(f"{path} : erreur {error.code}, {error.read(200).decode(errors='replace').strip()}") from error


def seconds(value):
    value = int(value or 0)
    return value // 1000 if value > 100_000_000_000 else value


def read_texts(version, language, keys):
    """Textes du jeu demandés, débarrassés de leurs balises."""
    found = dict.fromkeys(keys, "")
    for line in comlink("/localization", {"payload": {"id": f"{version}:{language}"}, "unzip": True}, 180)[f"Loc_{language}.txt"].splitlines():
        key, sep, value = line.partition("|")
        if sep and key in found:
            found[key] = s.clean(value)
    return found


def event_names(keys, cache):
    """Noms français des événements, relus seulement quand les textes du jeu changent."""
    version = comlink("/metadata", {})["latestLocalizationBundleVersion"]
    if version == cache["version"] and all(k in cache["names"] for k in keys):
        return cache["names"], version
    return read_texts(version, "FRE_FR", keys), version


def english_names(keys, cache, version):
    """Noms anglais des personnages : ils servent seulement à reconnaître les fichiers de vignettes."""
    if version == cache["englishVersion"] and all(k in cache["english"] for k in keys):
        return cache["english"], version
    return read_texts(version, "ENG_US", keys), version


UNITS, SKILL, ABILITY = "137438953472", "4", "2097152"  # collections de /data


def game_data(version, items, name):
    return comlink("/data", {"payload": {"version": version, "includePveUnits": False, "items": items}, "enums": False}, 300)[name]


def unit_keys(ids, cache):
    """Clé de texte du nom de chaque personnage. Lecture lourde : seulement si un personnage est nouveau."""
    known = cache["unitKeys"]
    if all(i in known for i in ids) and cache["legends"] is not None:
        return known, cache["legends"]
    game = comlink("/metadata", {})["latestGamedataVersion"]
    units = game_data(game, UNITS, "units")
    wanted = set(ids)
    found = {u["baseId"]: u["nameKey"] for u in units if u.get("baseId") in wanted and u.get("nameKey")}
    legends = [u["baseId"] for u in units if u.get("baseId") in wanted and (u.get("legend") or "galactic_legend" in (u.get("categoryId") or []))]
    return {i: found.get(i) or known.get(i) or f"UNIT_{i}_NAME" for i in ids}, sorted(set(legends))


def read_events(cache):
    raw = [e for e in comlink("/getEvents", {"enums": False}).get("gameEvent", []) if e.get("instance")]
    names, version = event_names({e.get("nameKey", "") for e in raw} | set(cache["unitKeys"].values()), cache)
    now, events = time.time(), []
    for e in raw:
        for run in e["instance"]:
            start, end = seconds(run.get("startTime")), seconds(run.get("endTime"))
            if end > max(start, now - s.DAY):
                name = names.get(e.get("nameKey", "")) or s.readable(e.get("nameKey") or e["id"])
                events.append({"id": e["id"], "type": e.get("type"), "name": name, "start": start, "end": end})
    return events, names, version


def read_player():
    code = "".join(c for c in os.environ.get("ALLY_CODE", "") if c.isdigit())
    if len(code) != 9:
        raise RuntimeError("ALLY_CODE doit contenir vos 9 chiffres")
    p = comlink("/player", {"payload": {"allyCode": code}, "enums": False})
    return m.read_roster(p.get("rosterUnit") or []), {"id": p["playerId"], "name": p.get("name", ""), "guildId": p.get("guildId", ""), "offset": p.get("localTimeZoneOffsetMinutes")}


def read_guild(player):
    if not player["guildId"]:
        return {}
    g = comlink("/guild", {"payload": {"guildId": player["guildId"], "includeRecentGuildActivityInfo": True}, "enums": False})
    g = g.get("guild", g)
    me = next((m for m in g.get("member", []) if m["playerId"] == player["id"]), {})
    tickets = next((int(c.get("currentValue") or 0) for c in me.get("memberContribution", []) if c.get("type") == 2), None)
    raids = sorted(g.get("recentRaidResult") or [], key=lambda r: seconds(r.get("endTime")))
    last = None
    if raids:
        mine = next((m for m in raids[-1].get("raidMember", []) if m.get("playerId") == player["id"]), {})
        last = {"end": seconds(raids[-1]["endTime"]), "score": int(mine.get("memberProgress") or 0)}
    return {"name": (g.get("profile") or {}).get("name", ""), "reset": seconds(g.get("nextChallengesRefresh")), "tickets": tickets, "raid": last}


def explain(error):
    if isinstance(getattr(error, "reason", None), ConnectionRefusedError):
        return "Comlink n'est pas encore prêt, nouvel essai automatique"
    return str(error)


def keep_roster(units, since=float("inf"), same=True):
    """since : début de la lecture. same : même compte qu'à la lecture précédente."""
    global roster
    with lock:
        if roster.get("swapped", 0) >= since:  # échange coché pendant la lecture : elle est déjà dépassée
            return
        if not units and roster["units"]:  # réponse vide du jeu : tous les modules passeraient pour retirés
            raise RuntimeError("profil reçu sans personnages")
        roster = {"at": int(time.time()), "units": units, "loose": m.loosened(roster["units"], units, roster["loose"], int(time.time())) if same else []}
        save_roster()


def save_roster():
    temp = ROSTER.with_suffix(".tmp")
    temp.write_text(json.dumps(roster))
    temp.replace(ROSTER)


def refresh():
    """Chaque lecture est indépendante : un échec garde les dernières données connues."""
    with lock:
        cache = dict(state["cache"])
    new, errors = {}, []
    try:
        since = time.time()
        units, new["player"] = read_player()
        keep_roster(units, since, cache["player"].get("id", new["player"]["id"]) == new["player"]["id"])
        new["guild"] = read_guild(new["player"])
    except Exception as error:
        errors.append(f"Profil et guilde : {explain(error)}")
    try:
        new["unitKeys"], new["legends"] = unit_keys([u["id"] for u in roster["units"]], cache)
        cache["unitKeys"] = new["unitKeys"]
    except Exception as error:  # sans gravité : les personnages gardent leur identifiant en attendant
        log.warning("Noms des personnages non lus : %s", error)
    try:
        new["events"], new["names"], new["version"] = read_events(cache)
    except Exception as error:
        errors.append(f"Événements : {explain(error)}")
    try:
        if new.get("version"):
            new["english"], new["englishVersion"] = english_names(set(cache["unitKeys"].values()), cache, new["version"])
    except Exception as error:  # sans gravité : les fichiers se reconnaissent aussi par le nom français
        log.warning("Noms anglais non lus : %s", error)
    new["error"] = " | ".join(errors)
    if len(errors) < 2:
        new["at"] = int(time.time())
    if errors:
        log.warning("Lecture incomplète : %s", new["error"])
    with lock:
        state["cache"].update(new)
        save()


# ---------- Notifications ----------
def push(title, text, priority=3):
    ntfy = state["settings"]["ntfy"]
    headers = {"Content-Type": "application/json"}
    if ntfy["token"]:
        headers["Authorization"] = "Bearer " + ntfy["token"]
    body = {"topic": ntfy["topic"], "title": title, "message": text, "priority": priority}
    with urlopen(Request(ntfy["server"].rstrip("/") + "/", json.dumps(body).encode(), headers), timeout=15):
        pass


def time_of(at, tz):
    return datetime.fromtimestamp(at, ZoneInfo(tz)).strftime("%H:%M")


def still_useful(ident, now):
    """Une case cochée se garde jusqu'à deux jours après la fin, inscrite dans l'identifiant."""
    end = ident.rpartition("@")[2]
    return end.isdigit() and int(end) > now - 2 * s.DAY


def tick(now=None):
    now = int(now or time.time())
    with lock:
        settings, since = state["settings"], max(state["tick"] or now, now - 12 * s.HOUR)
        items = s.build(settings, state["customs"], state["cache"], state["done"], since - s.HOUR, now + 8 * s.DAY)
        alerts = s.due(items, settings["rules"], since, now) + list(s.questions(state["customs"], settings["rules"], since, now))
        if s.is_quiet(settings["quiet"], now, ZoneInfo(settings["tz"])):
            held = [a for a in alerts if not a["loud"]]
            # Les magasins et énergies de la nuit sont périmés au réveil, pas les rappels personnels.
            state["held"] += [{"id": a["id"], "ask": a.get("ask"), "late": a["title"] if a["moment"] else "", "end": a.get("end", 0)} for a in held if not a["moment"] or a["custom"]]
            alerts = [a for a in alerts if a["loud"]]
        elif state["held"]:  # fin des heures silencieuses : un seul résumé de ce qui reste à faire
            waiting = {h["id"] for h in state["held"]} - {a["id"] for a in alerts}
            alerts += [{"text": s.message(i, now, False), "loud": False} for i in items if i["id"] in waiting and not i["done"] and i["end"] > now]
            missed = {h["id"]: h for h in state["held"] if h.get("late") and h["end"] <= now}
            alerts += [{"text": f"{h['late']} (prévu à {time_of(h['end'], settings['tz'])})", "loud": False} for h in missed.values()]
            asked = {h["ask"] for h in state["held"] if h.get("ask")}
            alerts += [q for q in s.questions(state["customs"], settings["rules"], now - s.DAY, now) if q["ask"] in asked]
            state["held"] = []
        if alerts:
            title = "SWGOH" if len(alerts) == 1 else f"SWGOH : {len(alerts)} rappels"
            state["outbox"].append({"at": now, "title": title, "text": "\n".join(a["text"] for a in alerts), "priority": 4 if any(a["loud"] for a in alerts) else 3})
        state["tick"] = now
        state["customs"] = [c for c in state["customs"] if (s.finish(c) or now) > now - 2 * s.DAY]
        state["done"] = {k: v for k, v in state["done"].items() if still_useful(k, now)}
        state["outbox"] = [o for o in state["outbox"] if o["at"] > now - s.HOUR]
        waiting = list(state["outbox"])
        save()
    for entry in waiting:
        try:
            push(entry["title"], entry["text"], entry["priority"])
        except Exception as error:
            log.warning("Notification non envoyée, nouvel essai dans 30 s : %s", error)
            break
        with lock:
            state["outbox"].remove(entry)
            save()


def keep_fresh():
    """Relit le jeu toutes les 15 minutes. Après un échec : 15 s, 30 s, 60 s... (Comlink démarre après nous)."""
    pause = 15
    while True:
        try:
            refresh()
        except Exception:
            log.exception("Erreur de lecture")
        failed = bool(state["cache"]["error"])
        time.sleep(pause if failed else REFRESH)
        pause = min(pause * 2, REFRESH) if failed else 15


LEAGUE, DIVISIONS = 100, (25, 20, 15, 10, 5)  # Kyber, divisions 1 à 5 : 50 joueurs chacune


def best_players(pause):
    """Classement Kyber ; à défaut, membres des cinq guildes les plus puissantes (le classement est vide entre deux saisons)."""
    players, problem = [], ""
    for division in DIVISIONS:
        try:
            board = comlink("/getLeaderboard", {"payload": {"leaderboardType": 6, "league": LEAGUE, "division": division}, "enums": False})
            for part in [board, *(board.get("leaderboard") or [])]:
                players += [p.get("id") or p.get("playerId") for p in part.get("player") or []]
        except Exception as error:
            problem = explain(error)
        time.sleep(pause)
    if len(set(players)) < 25:
        log.warning("Classement Kyber vide ou illisible (%s) : lecture des meilleures guildes", problem or "aucun joueur")
        board = comlink("/getGuildLeaderboard", {"payload": {"leaderboardId": [{"leaderboardType": 3, "monthOffset": 0}], "count": 5}, "enums": False})
        for guild in [g for part in board.get("leaderboard") or [] for g in part.get("guild") or []][:5]:
            found = comlink("/guild", {"payload": {"guildId": guild.get("id") or guild.get("guildId"), "includeRecentGuildActivityInfo": False}, "enums": False})
            players += [p.get("playerId") for p in found.get("guild", found).get("member") or []]
            time.sleep(pause)
    return [p for p in dict.fromkeys(players) if p]


def read_usage(pause=1):
    """Modules des meilleurs joueurs Kyber, un profil public par seconde. Seuls des totaux par personnage sont gardés."""
    global usage
    players = best_players(pause)
    units, tiers, read, failed = {}, {}, 0, 0
    progress.update(read=0, total=len(players))
    try:
        for ident in players:
            try:
                found = comlink("/player", {"payload": {"playerId": ident}, "enums": False}).get("rosterUnit") or []
                w.tally(units, found)
                k.tally(tiers, found)
                read, failed = read + 1, 0
            except Exception as error:
                failed += 1
                log.warning("Profil non lu : %s", explain(error))
                if failed >= 5:
                    raise RuntimeError("lecture des meilleurs joueurs interrompue") from error
                time.sleep(20 * pause)  # le jeu limite le nombre de demandes
            progress["read"] = read
            time.sleep(pause)
        if read < 25:
            raise RuntimeError(f"seulement {read} joueurs lus")
    finally:
        progress.update(read=0, total=0)
    fresh = {"at": int(time.time()), "players": read, "units": units, "skills": tiers, "combos": True}
    temp = USAGE.with_suffix(".tmp")
    temp.write_text(json.dumps(fresh))
    temp.replace(USAGE)
    usage = fresh
    log.info("Modules de %s joueurs lus", read)


def keep_usage():
    """Une lecture par semaine, après la première lecture réussie du profil. Nouvel essai une heure après un échec."""
    while True:
        wait = 60
        if read_now.is_set() or (state["cache"]["at"] and (time.time() - usage["at"] > 7 * s.DAY or not usage.get("skills"))):
            read_now.clear()
            progress["error"] = ""
            try:
                read_usage()
            except Exception as error:
                progress["error"] = explain(error)[:300]
                log.warning("Meilleurs joueurs : %s", progress["error"])
                wait = s.HOUR
        read_now.wait(wait)


def read_notes(kind):
    """Un onglet du document de la communauté. Google renvoie le premier onglet si le nom n'existe plus : trop peu de lignes le trahit."""
    with urlopen(Request(NOTES + NOTE_TABS[kind], headers={"User-Agent": "echeances-swgoh"}), timeout=60) as response:
        found = k.notes(response.read(5_000_000).decode("utf-8", "replace"))
    if len(found) < 30:
        raise RuntimeError(f"document modifié, {len(found)} lignes reconnues")
    return found


def read_skills():
    """Capacités relues quand le jeu change, notes chaque semaine. Un échec garde les données précédentes."""
    global abilities, skills_error
    new, errors = dict(abilities), []
    try:
        meta = comlink("/metadata", {})
        game, texts = meta["latestGamedataVersion"], meta["latestLocalizationBundleVersion"]
        if game != new["game"]:
            new.update(table=k.table(game_data(game, SKILL, "skill"), game_data(game, ABILITY, "ability")), texts="")
        if texts != new["texts"]:
            keys = k.text_keys(new["table"])
            new.update(words={"fr": read_texts(texts, "FRE_FR", keys), "en": read_texts(texts, "ENG_US", keys)}, texts=texts)
        new["game"] = game
    except Exception as error:
        new = dict(abilities)
        errors.append(f"Capacités du jeu : {explain(error)}")
    if time.time() - new["notesAt"] > 7 * s.DAY:
        try:
            new["notes"], new["notesAt"] = {kind: read_notes(kind) for kind in NOTE_TABS}, int(time.time())
        except Exception as error:
            errors.append(f"Notes de la communauté : {explain(error)}")
    skills_error = " | ".join(errors)
    if new != abilities:
        temp = SKILLS.with_suffix(".tmp")
        temp.write_text(json.dumps(new, ensure_ascii=False))
        temp.replace(SKILLS)
        abilities = new
    if errors:
        raise RuntimeError(skills_error)


def keep_skills():
    """Première lecture dès que le profil est lu, puis une vérification par heure. Après un échec : 30 s, 60 s... jusqu'à une heure."""
    pause = 30
    while True:
        wait = 15
        if state["cache"]["at"]:
            skills_now.clear()
            try:
                read_skills()
                wait, pause = s.HOUR, 30
            except Exception as error:
                log.warning("Zêtas et omicrons : %s", error)
                wait, pause = pause, min(pause * 2, s.HOUR)
        skills_now.wait(wait)


def loop(work, pause):
    while True:
        try:
            work()
        except Exception:
            log.exception("Erreur dans %s", work.__name__)
        time.sleep(pause)


# ---------- API de l'interface ----------
def view():
    now = int(time.time())
    with lock:
        settings, cache = state["settings"], state["cache"]
        tz = ZoneInfo(settings["tz"])
        items = s.build(settings, state["customs"], cache, state["done"], now - s.DAY, now + 8 * s.DAY)
        offset = cache["player"].get("offset")
        public = {**settings, "ntfy": {"server": settings["ntfy"]["server"], "topic": settings["ntfy"]["topic"], "hasToken": bool(settings["ntfy"]["token"])}}
        return {"now": now, "items": items, "settings": public, "customs": state["customs"], "favorites": favorites(), "ordered": state["ordered"], "goals": state["goals"], "fullSets": state["onlyFullSets"], "portraits": portraits(), "categories": s.CATEGORIES,
                "gameReset": None if offset is None else s.reset_from_offset(offset, now, tz), "player": cache["player"].get("name", ""),
                "guild": cache["guild"], "at": cache["at"], "modsAt": roster["at"], "error": cache["error"], "pending": len(state["outbox"]),
                "background": int(BACKGROUND.stat().st_mtime) if BACKGROUND.exists() else 0}


def favorites():
    """Favoris, du plus important au moins important."""
    if state["ordered"]:
        return list(state["favorites"])
    return suggested()


def suggested():
    return w.automatic(roster["units"], state["favorites"], state["cache"]["legends"] or [], usage["units"])


def ranking():
    """Classement conseillé, avec ce qui l'explique, pour l'aperçu."""
    with lock:
        legends = w.LEGENDS | set(state["cache"]["legends"] or [])
        return {"at": usage["at"], "players": usage["players"], "list": [{"id": i, "legend": i in legends, "speed": w.demand(i, usage["units"])} for i in suggested()]}


def portraits():
    """Vignettes enregistrées : identifiant et date, pour rafraîchir le navigateur quand l'image change."""
    return {f.name: int(f.stat().st_mtime) for f in PORTRAITS.iterdir() if ident_ok(f.name)} if PORTRAITS.exists() else {}


def ident_ok(ident):
    return bool(re.fullmatch(r"[A-Za-z0-9_]{1,80}", ident))


def modules():
    with lock:
        english = state["cache"]["english"]
        keys, texts, units, at = state["cache"]["unitKeys"], state["cache"]["names"], roster["units"], roster["at"]
        names = {i: texts.get(k, "") for i, k in keys.items()}
    characters = [{**c, "en": english.get(keys.get(c["id"], ""), "")} for c in m.analyse(units, names)]
    return {"at": at, "characters": characters, "limits": m.LIMITS, "slots": m.SLOTS, "stats": m.STATS, "colors": m.COLORS,
            "sets": {k: name for k, (name, _) in m.SETS.items()}}


def upgrades():
    """Zêtas et omicrons à poser, pour la page du même nom."""
    with lock:
        cache, units, ranked = state["cache"], roster["units"], favorites()
        english = {i: cache["english"].get(key, "") for i, key in cache["unitKeys"].items()}
        at = roster["at"]
        known, tiers = abilities, usage.get("skills") or {}
    found = k.advise(units, ranked, known["table"], known["notes"], tiers, english, known["words"])
    return {**found, "at": at, "ready": bool(known["table"]) and any(u.get("skills") for u in units), "notesAt": known["notesAt"], "error": skills_error,
            "usage": {"at": usage["at"] if usage.get("skills") else 0, "players": usage["players"], **progress}}


def finish(idents):
    """Personnages terminés : leurs modules ne bougent plus tant que rien de nouveau n'arrive. Tous les modules d'aujourd'hui sont considérés comme vus."""
    everything = [*roster["loose"], *(x for c in roster["units"] for x in c["mods"])]
    after = [i for i in state["favorites"] if i in idents], {x["id"]: w.stamp(x) for x in everything if x.get("id")}
    if after != (state["kept"], state["seen"]):
        state["kept"], state["seen"] = after
        save()


def exchanges():
    with lock:
        units, ranked, legends, goals = roster["units"], favorites(), state["cache"]["legends"] or [], dict(state["goals"])
        loose, full, kept, seen = list(roster["loose"]), state["onlyFullSets"], list(state["kept"]), dict(state["seen"])
        before = (ranked, goals, full, kept, roster["at"])
    found = w.advise(units, ranked, usage["units"], legends, full, goals, loose, kept, seen)
    with lock:
        # Les premiers de la liste sans échange sont terminés. Seule une lecture du jeu le prouve, pas les échanges cochés ici.
        same = before == (favorites(), state["goals"], state["onlyFullSets"], state["kept"], roster["at"])
        busy = {x["id"] for x in found["swaps"]}
        if same and usage["at"] and not roster.get("swapped") and not busy & set(kept):
            first = next((n for n, i in enumerate(ranked) if i in busy), len(ranked))
            finish(set(kept) | set(ranked[:first]))
    return {**found, "kept": len(state["kept"]), "usage": {"at": usage["at"], "players": usage["players"], **progress}}


def placement(query):
    number = lambda key, low, high: min(high, max(low, int((query.get(key) or ["0"])[0] or 0)))
    slot, speed = number("slot", 1, 6), number("speed", 0, 40)
    mod = {"slot": slot, "set": number("set", 0, 8), "dots": number("dots", 5, 6), "tier": number("tier", 1, 5), "level": 15, "primary": number("primary", 0, 99),
           "stats": [[m.SPEED, speed, 1]] if speed and slot != m.ARROW else []}
    with lock:
        units, ranked, legends, goals = roster["units"], favorites(), state["cache"]["legends"] or [], dict(state["goals"])
    return w.place(units, ranked, usage["units"], legends, mod, goals)


def leads(value):
    value = sorted({int(v) for v in value}, reverse=True)
    if len(value) > 8 or any(not 0 <= v <= 20160 for v in value):
        raise ValueError("Délais invalides")
    return value


def set_settings(body):
    new = json.loads(json.dumps(state["settings"]))
    if "reset" in body:
        s.to_minutes(body["reset"])
        new["reset"] = body["reset"]
    if "quiet" in body:
        quiet = body["quiet"]
        s.to_minutes(quiet["from"]), s.to_minutes(quiet["to"])
        new["quiet"] = {"on": bool(quiet["on"]), "from": quiet["from"], "to": quiet["to"]}
    for cat, rule in body.get("rules", {}).items():
        if cat not in s.RULES:
            raise ValueError("Catégorie inconnue")
        new["rules"][cat] = {"on": bool(rule["on"]), "leads": leads(rule["leads"]), "start": bool(rule["start"]), "loud": bool(rule["loud"])}
        if "ask" in s.RULES[cat]:
            new["rules"][cat]["ask"] = bool(rule.get("ask"))
    if "ntfy" in body:
        ntfy, url = body["ntfy"], urlparse(body["ntfy"]["server"].strip())
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ValueError("Adresse ntfy invalide")
        topic = ntfy["topic"].strip()
        if not 1 <= len(topic) <= 64 or not all(c.isascii() and (c.isalnum() or c in "-_") for c in topic):
            raise ValueError("Sujet ntfy : lettres, chiffres, - et _ seulement")
        server = ntfy["server"].strip()
        kept = new["ntfy"]["token"] if server == new["ntfy"]["server"] else ""
        new["ntfy"] = {"server": server, "topic": topic, "token": ntfy["token"].strip() if ntfy.get("token") else kept}
    state["settings"] = new


def set_custom(body):
    title, kind = str(body["title"]).strip()[:80], body["kind"]
    if not title:
        raise ValueError("Donnez un nom au rappel")
    cat = body.get("cat", "custom")
    if cat not in ("raid", "tw", "tb", "events", "custom"):
        raise ValueError("Catégorie inconnue")
    now = int(time.time())
    new = {"id": body["id"] if body.get("id") in {c["id"] for c in state["customs"]} else secrets.token_hex(4), "title": title, "cat": cat, "kind": kind, "note": str(body.get("note", "")).strip()[:120],
           "leads": None if body.get("leads") is None else leads(body["leads"])}
    if kind == "once":
        end, start, repeat = int(body["end"]), int(body.get("start") or now), int(body.get("repeatDays") or 0)
        if end <= now and not repeat:
            raise ValueError("Cette échéance est déjà passée")
        if not start <= end <= now + 400 * s.DAY or not 0 <= repeat <= 366:
            raise ValueError("Dates invalides")
        new.update(start=start, end=end, repeatDays=repeat)
    elif kind == "phases":
        end, phase, count, hours = (int(body[k]) for k in ("end", "phase", "count", "hours"))
        if (count, hours) not in s.FORMATS.get(cat, []) or not 1 <= phase <= count:
            raise ValueError("Phase inconnue")
        if not now < end <= now + hours * s.HOUR + 60:
            raise ValueError(f"Une phase dure {hours} h : vérifiez le temps restant")
        new.update(end=end, phase=phase, count=count, hours=hours)
    elif kind == "daily":
        s.to_minutes(body["time"])
        new.update(time=body["time"])
    elif kind == "weekly":
        s.to_minutes(body["time"])
        chosen = sorted({int(d) for d in body["weekdays"]})
        if not chosen or not all(0 <= d <= 6 for d in chosen):
            raise ValueError("Choisissez au moins un jour")
        new.update(time=body["time"], weekdays=chosen)
    elif kind == "hours":
        every = int(body["every"])
        if not 1 <= every <= 720:
            raise ValueError("Entre 1 et 720 heures")
        new.update(every=every, anchor=int(body.get("anchor") or now))
    else:
        raise ValueError("Type de rappel inconnu")
    others = [c for c in state["customs"] if c["id"] != new["id"]]
    if len(others) >= 100:
        raise ValueError("100 rappels au maximum")
    state["customs"] = [*others, new]


def act(path, body):
    if path == "/api/test":
        return push("SWGOH", "Les notifications fonctionnent.")
    if path == "/api/refresh":
        return refresh()
    if path == "/api/usage":
        return read_now.set()
    if path == "/api/skills":  # nouvel essai après une lecture en échec
        return skills_now.set()
    with lock:
        if path == "/api/done":
            if body["done"]:
                state["done"][str(body["id"])[:200]] = int(time.time())
            else:
                state["done"].pop(body["id"], None)
        elif path == "/api/settings":
            set_settings(body)
        elif path == "/api/favorite":
            ident = str(body["id"])[:80]
            rest = [f for f in state["favorites"] if f != ident]
            state["favorites"] = [*rest, ident][-300:] if body["on"] else rest
        elif path == "/api/order":  # sans liste : retour au classement conseillé
            wanted = [str(i) for i in body.get("ids") or []]
            if wanted and (len(set(wanted)) != len(wanted) or set(wanted) != set(state["favorites"])):
                raise ValueError("La liste des favoris a changé, rechargez la page")
            state["favorites"], state["ordered"], state["kept"] = wanted or state["favorites"], bool(wanted), []
        elif path == "/api/goal":  # sans objectif connu : retour à l'automatique
            ident, goal = str(body["id"])[:80], body["goal"]
            state["goals"].pop(ident, None)
            state["kept"] = [i for i in state["kept"] if i != ident]
            if goal in w.GOALS:
                state["goals"][ident] = goal
        elif path == "/api/sets":
            state["onlyFullSets"], state["kept"] = bool(body["on"]), []
        elif path == "/api/keep":  # garder les modules actuels de toute l'équipe, ou tout recalculer
            finish(set(state["favorites"]) if body["on"] else set())
        elif path == "/api/swapped":  # la prochaine lecture du jeu rétablit la réalité en cas d'erreur
            roster["units"], roster["loose"] = m.swap(roster["units"], roster["loose"], str(body["to"]), [str(i) for i in body["mods"]], int(time.time()))
            roster["swapped"] = time.time()
            roster["at"] += 1  # les autres appareils rechargent leurs modules
            save_roster()
        elif path == "/api/loose/delete":  # module vendu ; sans identifiant : tout l'inventaire retenu
            roster["loose"] = [x for x in roster["loose"] if body.get("id") and x["id"] != body["id"]]
            save_roster()
        elif path == "/api/portrait/delete":  # sans identifiant : toutes les vignettes
            for ident in [str(body["id"])] if body.get("id") else list(portraits()):
                if ident_ok(ident):
                    (PORTRAITS / ident).unlink(missing_ok=True)
        elif path == "/api/custom":
            set_custom(body)
        elif path == "/api/background/delete":
            BACKGROUND.unlink(missing_ok=True)
        elif path == "/api/custom/delete":
            state["customs"] = [c for c in state["customs"] if c["id"] != body["id"]]
        else:
            raise LookupError
        save()


BACKGROUND = DATA / "background"
PORTRAITS = DATA / "portraits"  # une image par personnage, nommée par son identifiant
IMAGES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"RIFF": "image/webp"}


def image_type(data):
    kind = next((k for magic, k in IMAGES.items() if data.startswith(magic)), None)
    return None if kind == "image/webp" and data[8:12] != b"WEBP" else kind


TYPES = {".webp": "image/webp", ".woff2": "font/woff2", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8"}
ASSETS = {f"/assets/{f.name}": (f"assets/{f.name}", TYPES[f.suffix]) for f in (WEB / "assets").iterdir() if f.suffix in TYPES}
FILES = {**ASSETS, "/": ("index.html", "text/html; charset=utf-8"), "/icon.svg": ("icon.svg", "image/svg+xml"),
         "/icon.png": ("icon.png", "image/png"), "/icon-192.png": ("icon-192.png", "image/png"), "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json")}


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body, kind="application/json", cache="no-cache"):
        body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/state":
            self.reply(200, view())
        elif path == "/api/mods":
            self.reply(200, modules())
        elif path == "/api/swaps":
            self.reply(200, exchanges())
        elif path == "/api/skills":
            self.reply(200, upgrades())
        elif path == "/api/ranking":
            self.reply(200, ranking())
        elif path == "/api/place":
            try:
                self.reply(200, placement(parse_qs(urlparse(self.path).query)))
            except ValueError:
                self.reply(400, {"error": "Module invalide"})
        elif path == "/api/events":  # données brutes, pour comprendre un événement mal affiché
            self.reply(200, state["cache"]["events"])
        elif path == "/api/health":
            self.reply(200, {"ok": True})
        elif path in FILES:
            self.reply(200, (WEB / FILES[path][0]).read_bytes(), FILES[path][1], "max-age=604800" if path in ASSETS else "no-cache")
        elif path == "/api/background" and BACKGROUND.exists():
            data = BACKGROUND.read_bytes()
            self.reply(200, data, image_type(data) or "application/octet-stream", "max-age=604800")
        elif path.startswith("/portraits/") and ident_ok(path[11:]) and (PORTRAITS / path[11:]).exists():
            data = (PORTRAITS / path[11:]).read_bytes()
            self.reply(200, data, image_type(data) or "application/octet-stream", "max-age=31536000, immutable")
        else:
            self.reply(404, {"error": "Introuvable"})

    def do_POST(self):
        kind = self.headers.get("Content-Type", "").split(";")[0]
        if urlparse(self.path).path == "/api/background":
            return self.save_background(kind)
        if urlparse(self.path).path == "/api/portrait":
            return self.save_portrait(kind)
        # Un site tiers ne peut pas envoyer ce type de contenu sans autorisation du navigateur.
        if kind != "application/json":
            return self.reply(415, {"error": "JSON attendu"})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > 100_000:
                return self.reply(413, {"error": "Trop long"})
            act(urlparse(self.path).path, json.loads(self.rfile.read(size) or b"{}"))
            self.reply(200, view())
        except KeyError:
            self.reply(400, {"error": "Demande incomplète"})
        except LookupError:
            self.reply(404, {"error": "Introuvable"})
        except (ValueError, TypeError, AttributeError) as error:
            self.reply(400, {"error": str(error)})
        except OSError as error:
            self.reply(502, {"error": f"Service injoignable : {error}"})

    def read_image(self, kind, limit):
        """Image envoyée, ou None après avoir répondu l'erreur."""
        size = int(self.headers.get("Content-Length") or 0)
        if kind not in IMAGES.values() or not 0 < size <= limit * 1_000_000:
            self.close_connection = True
            return self.reply(400, {"error": f"Image JPEG, PNG ou WebP de {limit} Mo au maximum"})
        data = self.rfile.read(size)
        return data if image_type(data) else self.reply(400, {"error": "Ce fichier n'est pas une image reconnue"})

    def save_background(self, kind):
        if data := self.read_image(kind, 12):
            BACKGROUND.write_bytes(data)
            self.reply(200, view())

    def save_portrait(self, kind):
        ident = (parse_qs(urlparse(self.path).query).get("id") or [""])[0]
        if data := self.read_image(kind, 1):
            if not ident_ok(ident):
                return self.reply(400, {"error": "Personnage inconnu"})
            PORTRAITS.mkdir(exist_ok=True)
            temp = PORTRAITS / f".{ident}.{threading.get_ident()}"
            temp.write_bytes(data)
            temp.replace(PORTRAITS / ident)
            self.reply(200, {"ok": True})  # réponse courte : un import en envoie des centaines

    def log_message(self, *args):
        pass


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # sinon Docker attend 10 s avant de forcer l'arrêt
    threading.Thread(target=keep_fresh, daemon=True).start()
    threading.Thread(target=keep_usage, daemon=True).start()
    threading.Thread(target=keep_skills, daemon=True).start()
    threading.Thread(target=loop, args=(tick, 30), daemon=True).start()
    port = int(os.environ.get("PORT", "8080"))
    log.info("Application prête sur le port %s", port)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()

"""Calcul des échéances du jeu. Fonctions pures : aucune lecture réseau ni fichier."""
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HOUR, DAY = 3600, 86400
PERMANENT = 4_000_000_000  # les événements permanents se terminent en 2126
GAC = 10  # type des événements de Grande Arène
TICKETS_MAX = 600

# Horaires pour un reset à minuit (swgoh.wiki, Basic Information). Tout se décale avec le reset.
DAILY = {
    "shops": ("Magasins actualisés", [6, 12, 18, 0]),
    "fleetshop": ("Magasin de la flotte actualisé", [12, 18, 21]),
    "energy": ("Énergie bonus à récupérer", [12, 18, 21]),
    "arena": ("Récompenses d'arène", [18]),
    "fleet": ("Récompenses d'arène de la flotte", [19]),
}
ENERGY_NOTE = {12: "Énergie, modules et cantina", 18: "Énergie et vaisseaux", 21: "Énergie"}

CATEGORIES = {
    "quests": "Quêtes du jour", "challenges": "Défis", "tickets": "Tickets de raid", "raid": "Raid", "gac": "Grande Arène",
    "tw": "Guerre de territoire", "tb": "Bataille de territoire", "events": "Événements",
    "energy": "Énergie bonus", "shops": "Magasins", "fleetshop": "Magasin de la flotte",
    "arena": "Arène", "fleet": "Arène de la flotte", "custom": "Autres rappels",
}
# Guerres et batailles : (nombre de phases, durée d'une phase en heures).
FORMATS = {"tw": [(3, 24)], "tb": [(6, 24), (4, 36)]}
TW_HOURS = [24, 23, 24]  # relevé en jeu : défense et attaque durent 47 h à elles deux
TW_PHASES = ["inscription", "défense", "attaque"]
# leads : minutes avant l'échéance. start : prévenir aussi au début. loud : passe outre les heures silencieuses.
# ask : à la fin d'un événement de guilde, demander si le suivant est lancé.
RULES = {
    "quests": {"on": True, "leads": [120], "start": False, "loud": False},
    "challenges": {"on": True, "leads": [120], "start": False, "loud": False},
    "tickets": {"on": True, "leads": [120], "start": False, "loud": False},
    "raid": {"on": True, "leads": [1440, 180], "start": False, "loud": False, "ask": True},
    "gac": {"on": True, "leads": [180], "start": True, "loud": False},
    "tw": {"on": True, "leads": [180], "start": True, "loud": False, "ask": True},
    "tb": {"on": True, "leads": [180], "start": True, "loud": False, "ask": True},
    "events": {"on": True, "leads": [1440], "start": True, "loud": False},
    "energy": {"on": True, "leads": [0], "start": False, "loud": False},
    "shops": {"on": False, "leads": [0], "start": False, "loud": False},
    "fleetshop": {"on": False, "leads": [0], "start": False, "loud": False},
    "arena": {"on": False, "leads": [60], "start": False, "loud": False},
    "fleet": {"on": True, "leads": [60], "start": False, "loud": False},
    "custom": {"on": True, "leads": [0], "start": False, "loud": False},
}


def wall(day, minutes, tz):
    """Instant (epoch) d'une heure murale, `minutes` après minuit le jour `day`."""
    day += timedelta(days=minutes // 1440)
    minutes %= 1440
    return int(datetime(day.year, day.month, day.day, minutes // 60, minutes % 60, tzinfo=tz).timestamp())


def to_minutes(text):
    match = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", str(text))
    if not match:
        raise ValueError("Heure attendue au format HH:MM")
    return int(match[1]) * 60 + int(match[2])


def clean(text):
    """Retire les balises du jeu ([c], [FFC891], [-]) et met le nom sur une ligne."""
    text = re.sub(r"\[/?(?:c|b|i|-|[0-9A-Fa-f]{6})\]", "", text.replace("\\n", "\n"))
    return " · ".join(line.strip() for line in text.splitlines() if line.strip())


def item(ident, cat, title, start, end, **more):
    return {"id": f"{ident}@{end}", "cat": cat, "title": title, "start": start, "end": end, "note": "", "auto": False, **more}


def days(lo, hi, tz):
    day, last = datetime.fromtimestamp(lo, tz).date() - timedelta(days=2), datetime.fromtimestamp(hi, tz).date()
    while day <= last:
        yield day
        day += timedelta(days=1)


def daily_items(reset, tz, lo, hi):
    for day in days(lo, hi, tz):
        yield item("quests", "quests", "Quêtes du jour", wall(day, reset, tz), wall(day + timedelta(days=1), reset, tz), note="Quêtes et activités quotidiennes")
        for cat, (title, hours) in DAILY.items():
            for hour in hours:
                at = wall(day, (reset + hour * 60) % 1440, tz)
                yield item(f"{cat}{hour}", cat, title, at, at, note=ENERGY_NOTE[hour] if cat == "energy" else "")


def guild_items(guild, lo, hi):
    reset = guild.get("reset")
    if not reset:
        return
    base = reset
    while base > lo:
        base -= DAY
    current = reset - DAY
    while base <= hi:
        found = item("tickets", "tickets", "Tickets de raid", base, base + DAY)
        if base == current and guild.get("tickets") is not None:
            done = guild["tickets"]
            found["note"] = f"{done} sur {TICKETS_MAX}"
            found["auto"] = done >= TICKETS_MAX
        yield found
        base += DAY


def gac_items(start, end):
    """Une semaine : inscription 24 h, puis 3 manches de 24 h de défense et 24 h d'attaque."""
    phases = [("gacjoin", "inscription")]
    for n in range(3):
        phases += [(f"gacdef{n}", f"défense, manche {n + 1}"), (f"gacatt{n}", f"attaque, manche {n + 1}")]
    # La durée annoncée déborde d'un jour ou deux des semaines jouées (22 jours pour trois semaines).
    weeks = max(1, round((end - start) / (7 * DAY)))
    for day, begin in enumerate(range(start, start + weeks * 7 * DAY, DAY)):
        ident, name = phases[day % 7]
        yield item(ident, "gac", "Grande Arène : " + name, begin, begin + DAY, note="Phases calculées")


def readable(key):
    """Clé du jeu sans traduction : au moins lisible."""
    words = re.sub(r"_?(EVENT_)?NAME$", "", key).replace("_", " ").strip()
    return words.capitalize() if words else key


def is_challenge(event):
    """Défis du jour, personnages et vaisseaux. Certains n'ont pas « Défi » dans leur nom."""
    ident, name = event["id"].lower(), event["name"].lower().strip()
    if "galactic" in ident or "galactique" in name:
        return False
    return ident.startswith("challenge_") or ("ship" in ident and "challenge" in ident) or name.startswith("défi ") \
        or name == "chasseur de primes" \
        or ("vaisseau" in name and name.startswith(("matériaux ", "droïdes ", "amélioration")))


def is_grand_arena(event):
    """Le type arrive en nombre ou en texte selon les versions, et le nom n'est pas toujours traduit."""
    ident, name = event["id"].upper(), event["name"].upper()
    return str(event["type"]) == str(GAC) or "GRAND_ARENA" in ident or "CHAMPIONSHIP" in ident or bool(re.fullmatch(r"SEASON[ _]\d+([ _]EVENT[ _]NAME)?", name))


def seasons(events):
    """Une saison arrive en plusieurs événements qui se chevauchent : l'inscription commence avec le premier."""
    merged = []
    for event in sorted(events, key=lambda e: e["start"]):
        if merged and event["start"] < merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], event["end"])
        else:
            merged.append([event["start"], event["end"]])
    return merged


def is_ongoing(event):
    """Événement suivi sur la durée ou simple bonus : rien à cocher comme fait."""
    name = event["name"].lower().strip()
    return "conquest" in event["id"].lower() or name.startswith("conquête") or bool(re.search(r"récompenses (doubl|tripl)", name))


def marquee_items(event, reset, tz):
    """Événement d'un nouveau personnage : chaque palier se refait après chaque reset."""
    start, first = event["start"], True
    for day in days(event["start"], event["end"] + DAY, tz):
        end = min(wall(day, reset, tz), event["end"])
        if end > start:
            yield item("ev-" + event["id"], "events", event["name"], start, end, note="À refaire chaque jour", daily=True, again=not first)
            start, first = end, False


def event_items(events, reset, tz):
    arena, challenges = [], {}  # les défis d'une même échéance se font en un seul sim multiple
    for event in events:
        if is_challenge(event):
            challenges.setdefault(event["end"], []).append(event)
        elif is_grand_arena(event) and event["end"] < PERMANENT:
            arena.append(event)
        elif "marquee" in event["id"].lower() and event["end"] < PERMANENT:
            yield from marquee_items(event, reset, tz)
        elif event["end"] < PERMANENT:
            yield item("ev-" + event["id"], "events", event["name"], event["start"], event["end"], ongoing=is_ongoing(event))
    for start, end in seasons(arena):
        yield from gac_items(start, end)
    for end, group in challenges.items():
        if end < PERMANENT:
            count = len({e["id"] for e in group})
            yield item("challenges", "challenges", "Défis", min(e["start"] for e in group), end, note=f"{count} défis, sim multiple" if count > 1 else group[0]["name"])


def phase_times(c):
    """(numéro, début, fin) de la phase saisie et des suivantes."""
    hours = lambda n: TW_HOURS[n - 1] if c["cat"] == "tw" else c["hours"]
    out, end = [(c["phase"], c["end"] - hours(c["phase"]) * HOUR, c["end"])], c["end"]
    for n in range(c["phase"] + 1, c["count"] + 1):
        out.append((n, end, end + hours(n) * HOUR))
        end = out[-1][2]
    return out


def custom_items(customs, tz, lo, hi):
    for c in customs:
        base = {"custom": c["id"], "note": c.get("note", ""), "leads": c.get("leads")}
        ident, cat, title, kind = "c-" + c["id"], c.get("cat", "custom"), c["title"], c["kind"]
        if kind == "once":
            start, end, step = c["start"], c["end"], (c.get("repeatDays") or 0) * DAY
            if step:  # avance jusqu'à la première répétition utile
                skip = max(0, (lo - end) // step)
                start, end = start + skip * step, end + skip * step
            while start <= hi:
                yield item(ident, cat, title, start, end, **base)
                if not step:
                    break
                start, end = start + step, end + step
        elif kind == "phases":
            for n, start, end in phase_times(c):
                name = TW_PHASES[n - 1] if cat == "tw" else f"phase {n} sur {c['count']}"
                yield item(ident, cat, f"{title} : {name}", start, end, **base)
        elif kind == "hours":
            step = c["every"] * HOUR
            at = c["anchor"] + max(0, (lo - c["anchor"]) // step) * step
            while at <= hi:
                yield item(ident, cat, title, at, at, **base)
                at += step
        else:
            minutes = to_minutes(c["time"])
            for day in days(lo, hi, tz):
                if kind == "daily" or day.weekday() in c["weekdays"]:
                    at = wall(day, minutes, tz)
                    yield item(ident, cat, title, at, at, **base)


def finish(c):
    """Fin d'un événement de guilde saisi, None s'il se répète."""
    if c.get("cat") not in ("raid", "tw", "tb") or c.get("repeatDays"):
        return None
    if c["kind"] == "phases":
        return phase_times(c)[-1][2]
    return c["end"] if c["kind"] == "once" else None


def questions(customs, rules, since, now):
    """Événements de guilde finis dans ]since, now] et sans successeur déjà saisi."""
    same = lambda a, b: (a == "raid") == (b == "raid")  # une guerre et une bataille n'ont jamais lieu en même temps
    for c in customs:
        over, rule = finish(c), rules[c.get("cat", "custom")]
        if over and c["cat"] == "tw":
            over += DAY  # le bilan de la guerre dure encore 24 h (swgoh.wiki, Territory War)
        if over and since < over <= now and rule["on"] and rule.get("ask") and not any(same(o["cat"], c["cat"]) and (finish(o) or 0) > now for o in customs):
            following = "Un nouveau raid est-il lancé" if c["cat"] == "raid" else "Une guerre ou une bataille est-elle lancée"
            yield {"id": "ask-" + c["id"], "text": f"{c['title']} : terminé. {following} ? Ajoutez l'événement dans l'application.", "loud": rule["loud"], "moment": False, "ask": c["id"]}


def build(settings, customs, cache, done, lo, hi):
    """Toutes les échéances qui touchent la période [lo, hi], triées par fin."""
    tz = ZoneInfo(settings["tz"])
    found = [*daily_items(to_minutes(settings["reset"]), tz, lo, hi), *guild_items(cache.get("guild") or {}, lo, hi),
             *event_items(cache.get("events") or [], to_minutes(settings["reset"]), tz), *custom_items(customs, tz, lo, hi)]
    unique = {i["id"]: i for i in found if i["end"] >= lo and i["start"] <= hi}
    for i in unique.values():
        i["done"] = i["auto"] or (i["id"] in done and not i.get("ongoing"))
    return sorted(unique.values(), key=lambda i: (i["end"], i["title"]))


def span(seconds):
    minutes = max(0, round(seconds / 60))
    if minutes < 60:
        return f"{minutes} min"
    if minutes < 48 * 60:
        return f"{minutes // 60} h" + (f" {minutes % 60:02d}" if minutes % 60 else "")
    return f"{minutes // 1440} j" + (f" {minutes % 1440 // 60} h" if minutes % 1440 // 60 else "")


def message(i, now, starting):
    note = f" ({i['note']})" if i["note"] and i["note"] != "Phases calculées" else ""
    if i["start"] == i["end"]:
        return i["title"] + note + ("" if i["end"] <= now + 30 else f" dans {span(i['end'] - now)}")
    if starting:
        return f"{i['title']} : c'est commencé, fin dans {span(i['end'] - now)}{note}"
    return f"{i['title']} : fin dans {span(i['end'] - now)}{note}" if i["end"] > now + 30 else f"{i['title']} : terminé"


def due(items, rules, since, now):
    """Rappels dont l'heure est tombée dans ]since, now]."""
    out = []
    for i in items:
        rule = rules[i["cat"]]
        if i["done"] or not rule["on"]:
            continue
        moment = i["start"] == i["end"]
        leads = i["leads"] if i.get("leads") is not None else rule["leads"]
        if i.get("daily"):  # une échéance par jour : un rappel 24 h avant tomberait dès le début
            leads = [min(lead, 120) for lead in leads]
        hit = any(since < i["end"] - lead * 60 <= now for lead in leads)
        starting = not hit and rule["start"] and not moment and not i.get("again") and since < i["start"] <= now
        # Après une coupure, on ne rattrape que ce qui est encore utile.
        if (hit or starting) and (now < i["end"] or now - i["end"] <= 900):
            out.append({"id": i["id"], "end": i["end"], "moment": moment, "custom": bool(i.get("custom")), "title": i["title"], "loud": rule["loud"], "starting": starting, "text": message(i, now, starting)})
    return out


def is_quiet(quiet, now, tz):
    if not quiet["on"]:
        return False
    local = datetime.fromtimestamp(now, tz)
    minute, begin, end = local.hour * 60 + local.minute, to_minutes(quiet["from"]), to_minutes(quiet["to"])
    if begin == end:
        return False
    return begin <= minute < end if begin < end else minute >= begin or minute < end


def reset_from_offset(offset, now, tz):
    """Heure locale du reset d'après le décalage du profil : minuit dans le fuseau du jeu."""
    midnight = datetime.fromtimestamp(now, timezone(timedelta(minutes=offset))).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone(tz).strftime("%H:%M")

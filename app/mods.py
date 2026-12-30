"""Analyse des modules équipés, selon les règles du guide. Fonctions pures : aucune lecture réseau ni fichier."""

SLOTS = {1: "Carré", 2: "Flèche", 3: "Losange", 4: "Triangle", 5: "Cercle", 6: "Croix"}
SETS = {1: ("Santé", 2), 2: ("Attaque", 4), 3: ("Défense", 2), 4: ("Vitesse", 4), 5: ("Chances de critique", 2),
        6: ("Dégâts critiques", 4), 7: ("Pouvoir", 2), 8: ("Ténacité", 2)}
STATS = {1: "Santé fixe", 5: "Vitesse", 16: "Dégâts critiques", 17: "Pouvoir", 18: "Ténacité", 28: "Protection fixe",
         41: "Attaque fixe", 42: "Défense fixe", 48: "Attaque", 49: "Défense", 52: "Précision", 53: "Chances de critique",
         54: "Esquive des critiques", 55: "Santé", 56: "Protection"}
FLAT = {1, 5, 28, 41, 42}
COLORS = ["gris", "vert", "bleu", "violet", "or"]
SPEED, DODGE, ARROW = 5, 54, 2
# Couleur (1 = E gris ... 5 = A or) : vitesse maximale pour vendre, vitesse minimale pour améliorer.
LIMITS = {1: (4, 5), 2: (5, 7), 3: (5, 9), 4: (5, 12), 5: (9, 15)}
# Stats à calibrer d'abord : les moins utiles en premier.
REROLL = [42, 1, 18, 28, 49, 17, 41, 53, 55, 56, 48]
STRONG = 12  # niveau d'équipement qui permet les modules de Type VI
MOD_LEVEL = 50  # niveau de personnage à partir duquel on équipe des modules


def verdict(tier, speed):
    low, high = LIMITS[tier]
    return "sell" if speed <= low else "upgrade" if speed >= high else "keep"


def amount(stat):
    raw = stat.get("unscaledDecimalValue")
    value = int(raw) / 1e8 if raw else int(stat["statValueDecimal"]) / 1e4
    return round(value) if stat["unitStatId"] in FLAT else round(value * 100, 2)


def read_mod(raw):
    kind, primary = raw["definitionId"], raw["primaryStat"]["stat"]
    return {"id": raw.get("id") or "", "set": int(kind[0]), "dots": int(kind[1]), "slot": int(kind[2]), "tier": raw["tier"], "level": raw["level"],
            "tries": raw.get("rerolledCount") or 0, "cost": int((raw.get("removeCost") or {}).get("quantity") or 0), "primary": primary["unitStatId"], "main": amount(primary), "locked": bool(raw.get("locked")),
            "stats": [[s["stat"]["unitStatId"], amount(s["stat"]), s.get("statRolls") or 1] for s in raw.get("secondaryStat") or []]}


def read_roster(units):
    """Personnages qui peuvent porter des modules. Les vaisseaux n'ont pas de relique."""
    out = []
    for u in units:
        if not u.get("relic") or u["currentLevel"] < MOD_LEVEL:
            continue
        out.append({"id": u["definitionId"].split(":")[0], "gear": u["currentTier"], "stars": u.get("currentRarity", 7), "relic": max(0, u["relic"]["currentTier"] - 2),
                    "level": u["currentLevel"], "skills": {k["id"]: k.get("tier") or 0 for k in u.get("skill") or []},
                    "mods": sorted((read_mod(m) for m in u.get("equippedStatMod") or []), key=lambda m: m["slot"])})
    return out


def speed_of(mod):
    return next((value for stat, value, _ in mod["stats"] if stat == SPEED), 0)


def grown(old, new):
    """Vrai si new est le même module qu'old, amélioré depuis : le jeu a pu lui donner un autre identifiant."""
    if any(old[k] != new[k] for k in ("slot", "set", "primary")) or (new["dots"], new["tier"]) < (old["dots"], old["tier"]) or new["level"] < old["level"]:
        return False
    after = {stat: (value, rolls) for stat, value, rolls in new["stats"]}
    return len(old["stats"]) >= 3 and all(stat in after and after[stat][0] >= value and after[stat][1] >= rolls for stat, value, rolls in old["stats"])


def loosened(old, new, loose, at=0):
    """Modules vus équipés puis retirés : le jeu ne les transmet plus, on garde leur dernier état connu et leur dernier porteur."""
    worn, slots = {x["id"] for c in new for x in c["mods"]}, {}
    for c in new:
        for x in c["mods"]:
            slots.setdefault((x["slot"], x["set"]), []).append(x)
    left = [{**x, "last": {"on": c["id"], "at": at}} for c in old for x in c["mods"]]
    known = {x["id"]: x for x in [*loose, *left] if x.get("id") and x["dots"] >= 5}
    return [x for ident, x in known.items() if ident not in worn and not any(grown(x, y) for y in slots.get((x["slot"], x["set"]), []))]


def swap(units, loose, to, idents, at=0):
    """Échanges faits dans le jeu, notés sans attendre la prochaine lecture : le module remplacé va dans l'inventaire."""
    every = {x["id"]: x for x in [*loose, *(x for c in units for x in c["mods"])] if x.get("id")}
    moved = {every[i]["slot"]: {k: v for k, v in every[i].items() if k != "last"} for i in idents if i in every}
    if not moved or to not in {c["id"] for c in units}:
        raise ValueError("Cet échange n'est plus d'actualité, touchez Actualiser")
    after, taken = [], {x["id"] for x in moved.values()}
    for char in units:
        mods = [x for x in char["mods"] if x["id"] not in taken and not (char["id"] == to and x["slot"] in moved)]
        after.append({**char, "mods": sorted([*mods, *moved.values()] if char["id"] == to else mods, key=lambda x: x["slot"])})
    return after, loosened(units, after, loose, at)


# Note approchée de celle de swgoh.gg, déduite de 78 modules notés sur le site :
# (meilleur tirage en Type V, points pour ce tirage).
WEIGHTS = {5: (6, 12.8), 55: (1.125, 2.6), 56: (2.25, 1.9), 48: (0.563, 1.7), 49: (1.7, 1.2), 53: (2.25, 0), 17: (2.25, 1.3),
           18: (2.25, 0.2), 41: (45.6, 2.3), 42: (9.8, 0.2), 1: (428, 0.6), 28: (830, 1.5)}
SPEED_ARROW = 2  # une flèche à vitesse ne peut pas avoir de vitesse secondaire : le site compte double ses autres stats
LETTERS = ((73, "SSS"), (66, "SS"), (60.5, "S"), (44, "A"), (29, "B"), (15.7, "C"), (0, "D"))
ARROW_LETTERS = ((62, "SSS"), (55, "SS"), (46, "S"), (39, "A"), (25, "B"), (18, "C"), (0, "D"))


def points(stat, value):
    return value / WEIGHTS[stat][0] * WEIGHTS[stat][1] if stat in WEIGHTS else 0


def grade(mod):
    double = SPEED_ARROW if mod["slot"] == ARROW and mod["primary"] == SPEED else 1
    score = round(double * sum(points(stat, value) for stat, value, _ in mod["stats"]), 1)
    scale = ARROW_LETTERS if mod["slot"] == ARROW else LETTERS
    return {"score": score, "letter": next(letter for low, letter in scale if score >= low)}


def upgrade(mod, gear):
    """Prochaine étape d'un module qui mérite des matériaux : (famille, texte) ou None."""
    tier, dots, first = mod["tier"], mod["dots"], "Monter au niveau 15, puis " if mod["level"] < 15 else ""
    say = lambda text: first + text if first else text[0].upper() + text[1:]
    if mod["slot"] == ARROW:
        # Les seuils de vitesse secondaire ne valent pas pour les flèches : seulement celles des favoris.
        if mod["primary"] != SPEED or dots < 5:
            return None
        if dots == 5 and tier == 5:
            return ("arrow", say("passer en Type VI : +2 de vitesse")) if gear >= STRONG else None
        return ("arrow", say(f"améliorer en {COLORS[tier]}")) if tier < 5 and dots == 5 else None
    speed = speed_of(mod)
    if dots == 5 and verdict(tier, speed) == "upgrade":
        if tier < 5:
            return "slice", say(f"améliorer en {COLORS[tier]}")
        return ("slice", say("passer en Type VI")) if gear >= STRONG else None
    if dots == 6 and speed >= LIMITS[5][1]:
        if tier < 5:
            return "slice", say(f"améliorer en {COLORS[tier]}")
        rolls = next(r for stat, _, r in mod["stats"] if stat == SPEED)
        spare = [(REROLL.index(stat), stat, r) for stat, _, r in mod["stats"] if stat in REROLL and r >= 2]
        if rolls in (3, 4) and spare and mod["tries"] < 3:
            _, stat, r = min(spare)
            return "reroll", f"Calibrer : {STATS[stat].lower()} ({r} tirages)"
    return None


MAX_ROLLS = 5  # tirages au maximum sur une même stat secondaire


def next_step(mod, gear):
    """Étape conseillée, avec la chance d'ajouter de la vitesse. « extra » : la vitesse est déjà au maximum, l'étape ne sert qu'aux autres stats."""
    step = upgrade(mod, gear)
    if not step:
        return None
    kind, text = step
    rolls = {stat: r for stat, _, r in mod["stats"]}
    if kind != "slice" or mod["dots"] == 5 and mod["tier"] == 5:
        return {"kind": kind, "text": text}
    if rolls.get(SPEED, 0) >= MAX_ROLLS:
        return {"kind": "extra", "text": text}
    return {"kind": kind, "text": text, "odds": sum(r < MAX_ROLLS for r in rolls.values()) if len(rolls) == 4 else 0}


def poor(slot, mod):
    """Emplacement vide, ou module à changer dès qu'un meilleur existe."""
    if not mod or mod["dots"] < 5:
        return True
    if slot == ARROW:
        return mod["primary"] not in (SPEED, DODGE)
    return mod["level"] >= 12 and verdict(5 if mod["dots"] == 6 else mod["tier"], speed_of(mod)) == "sell"


def problems(char):
    """Points faibles d'un personnage : [poids, emplacement ou 0, texte]."""
    found, by_slot = [], {m["slot"]: m for m in char["mods"]}
    for slot in SLOTS:
        mod = by_slot.get(slot)
        if not mod:
            found.append([4, slot, "aucun module"])
            continue
        if mod["dots"] < 5:
            found.append([3, slot, f"seulement {mod['dots']} point{'s' if mod['dots'] > 1 else ''}"])
            continue
        weak = len(found)
        if slot == ARROW:
            if mod["primary"] not in (SPEED, DODGE):
                found.append([3, slot, f"{STATS.get(mod['primary'], 'autre stat').lower()} au lieu de vitesse"])
        elif mod["level"] >= 12:
            speed = speed_of(mod)
            if verdict(5 if mod["dots"] == 6 else mod["tier"], speed) == "sell":
                found.append([2, slot, f"vitesse {speed}, trop basse" if speed else "sans vitesse"])
        if mod["level"] < 15 and len(found) == weak:  # inutile de monter un module à remplacer
            found.append([1, slot, f"niveau {mod['level']}, à monter à 15"])
    for kind, (name, size) in SETS.items():
        count = sum(m["set"] == kind for m in char["mods"])
        if count % size:
            found.append([2, 0, f"Ensemble {name} incomplet : {count % size} module{'s' if count % size > 1 else ''} sur {size}"])
    return found


def analyse(roster, names):
    out = []
    for char in roster:
        mods = []
        for mod in char["mods"]:
            mods.append({**mod, "speed": speed_of(mod), "grade": grade(mod), "step": next_step(mod, char["gear"])})
        issues = problems(char)
        out.append({"id": char["id"], "name": names.get(char["id"]) or char["id"].replace("_", " ").capitalize(), "gear": char["gear"],
                    "relic": char["relic"], "main": char["gear"] >= STRONG, "score": round(sum(x["grade"]["score"] for x in mods) / len(mods)) if mods else None, "mods": mods, "issues": issues, "weight": sum(i[0] for i in issues)})
    return sorted(out, key=lambda c: (-c["relic"], -c["gear"], -c["weight"], c["name"]))

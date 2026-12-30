"""Usages des meilleurs joueurs et échanges de modules conseillés. Fonctions pures."""
import mods as m

# Légendes galactiques connues, complétées par la catégorie lue dans les données du jeu.
LEGENDS = {"GLREY", "SUPREMELEADERKYLOREN", "GRANDMASTERLUKE", "SITHPALPATINE", "JEDIMASTERKENOBI", "LORDVADER", "JABBATHEHUTT", "GLLEIA", "GLAHSOKATANO", "GLHONDO"}
ENOUGH = 10       # exemples nécessaires pour croire l'usage d'un personnage
PRIMARY = 15      # une stat principale idéale vaut 15 de vitesse
ARROW = 30         # une flèche à vitesse en donne 30 : aucun bonus d'ensemble ne le compense
EXTRA = 1 / 2.1     # valeur en vitesse d'un point de note : 1 de vitesse en vaut 2,1
WORTH = {2: 6, 4: 15}  # ensemble complet le plus utilisé, selon sa taille
KEEP = 0.9        # avance du module déjà en place : un échange doit rapporter au moins 1
KEEP_FAV = 1.9    # avance de plus s'il faut le prendre à un autre favori
SIX = 2             # une stat principale de Type VI est plus forte : +2 de vitesse pour une flèche
SIZES = {kind: size for kind, (_, size) in m.SETS.items()}


# ---------- Usages ----------
def tally(meta, units):
    """Ajoute un joueur aux totaux. Seuls des nombres par personnage sont gardés, aucun nom."""
    for char in m.read_roster(units):
        if char["gear"] < m.STRONG or len(char["mods"]) != 6 or any(x["dots"] < 5 for x in char["mods"]):
            continue
        t = meta.setdefault(char["id"], {"n": 0, "speed": 0, "primary": {}, "sets": {}, "rolls": {}})
        t["n"] += 1
        for x in char["mods"]:
            slot = t["primary"].setdefault(str(x["slot"]), {})
            slot[str(x["primary"])] = slot.get(str(x["primary"]), 0) + 1
            if x["slot"] != m.ARROW:
                t["speed"] += m.speed_of(x)
            for stat, _, rolls in x["stats"]:
                if stat != m.SPEED:
                    t["rolls"][str(stat)] = t["rolls"].get(str(stat), 0) + rolls
        for kind, size in SIZES.items():
            if sum(x["set"] == kind for x in char["mods"]) >= size:
                t["sets"][str(kind)] = t["sets"].get(str(kind), 0) + 1


def shares(counts):
    top = max(counts.values(), default=0)
    return {int(k): v / top for k, v in counts.items()} if top else {}


def profile(ident, meta):
    """Poids de chaque choix pour un personnage, entre 0 et 1. None sans assez d'exemples."""
    t = meta.get(ident)
    if not t or t["n"] < ENOUGH:
        return None
    return {"n": t["n"], "speed": round(t["speed"] / t["n"]), "primary": {int(s): shares(c) for s, c in t["primary"].items()},
            "sets": shares(t["sets"]), "rolls": shares(t["rolls"])}


def summary(ident, meta):
    """Ce qu'utilisent les meilleurs joueurs, pour l'affichage."""
    t = meta.get(ident)
    if not t or t["n"] < ENOUGH:
        return None
    best = lambda counts: sorted(((int(k), round(100 * v / t["n"])) for k, v in counts.items()), key=lambda x: -x[1])
    return {"n": t["n"], "speed": round(t["speed"] / t["n"]), "sets": best(t["sets"])[:3], "primary": {int(s): best(c)[:2] for s, c in t["primary"].items()}}


# Objectif choisi par le joueur pour un personnage. Les emplacements absents gardent l'usage des meilleurs joueurs.
GOALS = {
    "speed": {"rolls": {}, "sets": {4: 1}, "primary": {}},
    "damage": {"rolls": {48: 1, 41: 1, 53: 0.8, 17: 0.2}, "sets": {2: 1, 6: 1, 4: 0.8, 5: 0.7}, "primary": {4: {16: 1, 48: 0.7, 53: 0.5}, 6: {48: 1}}},
    "tank": {"rolls": {55: 1, 56: 1, 1: 0.8, 28: 0.8, 49: 0.9, 42: 0.5, 18: 0.4}, "sets": {1: 1, 3: 0.9, 4: 0.8, 8: 0.5}, "primary": {4: {55: 1, 56: 1, 49: 0.6}, 5: {55: 1, 56: 1}, 6: {55: 1, 56: 1, 49: 0.6}}},
    "potency": {"rolls": {17: 1}, "sets": {7: 1, 4: 1}, "primary": {6: {17: 1}}},
}
ROLL = 2.6  # points d'un tirage maximal d'une stat visée, comme la meilleure stat de la note


def aim(use, goal):
    """Usage d'un personnage, orienté par son objectif. « Automatique » : les meilleurs joueurs, tels quels."""
    if goal not in GOALS:
        return use
    wish, base = GOALS[goal], use["primary"] if use else {}
    return {"n": use["n"] if use else 0, "goal": goal, "rolls": wish["rolls"], "sets": wish["sets"], "primary": {**base, m.ARROW: {m.SPEED: 1}, **wish["primary"]}}


# ---------- Note ----------
def note(mod, use, current):
    """Valeur d'un module sur un personnage, en points de vitesse."""
    # Stats secondaires : poids de la note, modulé par ce que les meilleurs joueurs choisissent sur ce personnage.
    wanted = lambda stat: 0.4 + 1.2 * use["rolls"].get(stat, 0) if use else 1
    if use and "goal" in use:
        extra = sum(value / m.WEIGHTS[stat][0] * ROLL * use["rolls"].get(stat, 0) for stat, value, _ in mod["stats"] if stat in m.WEIGHTS and stat != m.SPEED)
    else:
        extra = sum(m.points(stat, value) * wanted(stat) for stat, value, _ in mod["stats"] if stat != m.SPEED)
    total = m.speed_of(mod) + EXTRA * extra
    total += SIX * (mod["dots"] == 6)
    if use:
        total += (ARROW if mod["slot"] == m.ARROW else PRIMARY) * use["primary"].get(mod["slot"], {}).get(mod["primary"], 0)
    elif mod["slot"] == m.ARROW:
        total += ARROW * (mod["primary"] == m.SPEED)
    elif mod["slot"] not in (1, 3) and (current is None or mod["primary"] == current["primary"]):
        total += PRIMARY  # sans exemple, on conserve la stat principale déjà choisie
    return total


def set_value(counts, use):
    total = 0
    for kind, count in enumerate(counts, 1):
        done = count // SIZES[kind]
        if done:
            weight = 0.25 + 0.75 * use["sets"].get(kind, 0) if use else (1 if kind == 4 else 0.6)
            total += done * WORTH[SIZES[kind]] * weight
    return total


def count_sets(mods):
    return tuple(sum(x["set"] == kind for x in mods) for kind in range(1, 9))


def fits(mod, char):
    return mod["dots"] < 6 or (char["gear"] >= m.STRONG and char["stars"] == 7)


def best_six(char, pool, use, taken_from, allow_break):
    """Meilleure combinaison de six modules, ensembles compris (programmation dynamique sur le nombre de pièces par ensemble)."""
    now = {x["slot"]: x for x in char["mods"]}
    states = {(0,) * 8: (0.0, ())}
    for slot in m.SLOTS:
        options = {}
        for key, mod in pool.items():
            if mod["slot"] != slot or not fits(mod, char):
                continue
            owner = key[0]
            value = note(mod, use, now.get(slot)) + (KEEP + KEEP_FAV if owner == char["id"] else 0 if owner in taken_from else KEEP_FAV)
            if mod["set"] not in options or value > options[mod["set"]][0]:
                options[mod["set"]] = (value, key)
        if not options:
            continue
        after = {}
        for counts, (total, keys) in states.items():
            for kind, (value, key) in options.items():
                new = counts[:kind - 1] + (counts[kind - 1] + 1,) + counts[kind:]
                if new not in after or total + value > after[new][0]:
                    after[new] = (total + value, keys + (key,))
        states = after
    held = count_sets(char["mods"])
    safe = lambda counts: allow_break or all(counts[k - 1] // SIZES[k] >= held[k - 1] // SIZES[k] for k in SIZES)
    return max(((total + set_value(counts, use), keys) for counts, (total, keys) in states.items() if safe(counts)), default=(0, ()))[1]


def place(roster, favorites, meta, legends, mod, goals={}):
    """Où mettre un module saisi à la main, dans l'ordre de priorité. Les stats secondaires non saisies sont ignorées des deux côtés."""
    bare = lambda x: {**x, "stats": [s for s in x["stats"] if s[0] == m.SPEED]}
    rank, legends = {ident: n for n, ident in enumerate(favorites, 1)}, LEGENDS | set(legends)
    found, refused = [], []
    for char in sorted(roster, key=lambda c: (rank.get(c["id"], len(rank) + 1), order(c, legends))):
        favorite = char["id"] in rank
        if not (favorite or char["gear"] >= m.STRONG):
            continue
        if not fits(mod, char):
            refused += [{"id": char["id"], "why": "gear"}] * favorite
            continue
        use, old = aim(profile(char["id"], meta), goals.get(char["id"])), next((x for x in char["mods"] if x["slot"] == mod["slot"]), None)
        new = {**mod, "primary": mod["primary"] or (old["primary"] if old else None), "set": mod["set"] or (old["set"] if old else 0)}
        rest = [x for x in char["mods"] if x["slot"] != mod["slot"]]
        before, after = count_sets(char["mods"]), count_sets([*rest, new])
        lost = [k for k in SIZES if after[k - 1] // SIZES[k] < before[k - 1] // SIZES[k]]
        done = [k for k in SIZES if after[k - 1] // SIZES[k] > before[k - 1] // SIZES[k]]
        alone = note(bare(new), use, old) - (note(bare(old), use, old) if old else 0)
        gain = alone + set_value(after, use) - set_value(before, use)
        if gain >= 1:
            found.append({"id": char["id"], "rank": rank.get(char["id"]), "gain": round(gain, 1), "old": old and {**old, "speed": m.speed_of(old), "grade": m.grade(old)}, "lost": lost, "sets": done})
        elif favorite:
            refused.append({"id": char["id"], "why": "set" if alone >= 1 and lost else "better"})
    first = rank.get(found[0]["id"], 0) if found else 0
    others = sorted((x for x in found if not x["rank"]), key=lambda x: -x["gain"])
    return {"found": [x for x in found if x["rank"]] + others, "refused": [x for x in refused if not first or rank[x["id"]] < first]}


def demand(ident, meta):
    """Vitesse que les meilleurs joueurs donnent à ce personnage par ses modules : stats secondaires, flèche et ensemble. None sans assez d'exemples.
    Eux aussi manquent de modules rapides : ils les mettent là où cela compte le plus."""
    t = meta.get(ident)
    if not t or t["n"] < ENOUGH:
        return None
    arrows, sets = t["primary"].get(str(m.ARROW), {}).get(str(m.SPEED), 0), t["sets"].get("4", 0)
    return round((t["speed"] + ARROW * arrows + WORTH[SIZES[4]] * sets) / t["n"])


def order(char, legends, meta={}):
    """Classement conseillé : légendes galactiques, puis vitesse donnée par les meilleurs joueurs. Relique et équipement départagent."""
    speed = demand(char["id"], meta)
    return (char["id"] not in legends, speed is None, -(speed or 0), -char["relic"], -char["gear"], char["id"])


def automatic(roster, favorites, legends, meta={}):
    """Ordre utilisé tant que le joueur n'a pas fixé le sien."""
    chars, legends = {c["id"]: c for c in roster}, LEGENDS | set(legends)
    return sorted((f for f in favorites if f in chars), key=lambda f: order(chars[f], legends, meta)) + [f for f in favorites if f not in chars]


def advise(roster, favorites, meta, legends, between=False, allow_break=False, goals={}, loose=()):
    """favorites : du plus important au moins important. Chacun choisit parmi ce que les précédents ont laissé."""
    chars, legends = {c["id"]: c for c in roster}, LEGENDS | set(legends)
    ranked = [chars[f] for f in favorites if f in chars]
    reserve = [c for c in roster if c["id"] not in favorites]
    free = {(c["id"], x["slot"]): x for c in reserve for x in c["mods"]}
    free |= {("", x["slot"], x["id"]): {**x, "cost": 0} for x in loose}  # inventaire : aucun propriétaire, rien à payer pour les retirer
    own = {c["id"]: {(c["id"], x["slot"]): x for x in c["mods"]} for c in ranked}
    out = []
    for rank, char in enumerate(ranked):
        pool = {**free, **own[char["id"]]}
        later = {c["id"] for c in ranked[rank + 1:]} if between else set()
        for ident in later:
            pool.update(own[ident])
        use, now = aim(profile(char["id"], meta), goals.get(char["id"])), {x["slot"]: x for x in char["mods"]}
        chosen = best_six(char, pool, use, later, allow_break)
        moves = []
        for key in chosen:
            mod, old = pool[key], now.get(key[1])
            if key[0] == char["id"]:
                continue
            free.pop(key, None)
            own.get(key[0], {}).pop(key, None)
            gain = note(mod, use, old) - (note(old, use, old) if old else 0)
            step = m.upgrade(mod, char["gear"])  # à faire une fois le module sur ce personnage
            moves.append({"slot": key[1], "from": key[0], "mod": {**mod, "speed": m.speed_of(mod), "grade": m.grade(mod)}, "old": old and {**old, "speed": m.speed_of(old), "grade": m.grade(old)},
                          "gain": round(gain, 1), "step": step and {"kind": step[0], "text": step[1]}, "cost": mod["cost"] + (old["cost"] if old else 0)})
        for key in own[char["id"]].keys() - set(chosen):  # les modules remplacés redeviennent disponibles pour les suivants
            free[key] = own[char["id"]][key]
        if moves:
            before, after = count_sets(char["mods"]), count_sets([pool[k] for k in chosen])
            extra = set_value(after, use) - set_value(before, use)
            done = lambda counts: {k for k in SIZES if counts[k - 1] // SIZES[k]}
            out.append({"id": char["id"], "rank": rank + 1, "legend": char["id"] in legends, "moves": sorted(moves, key=lambda x: -x["gain"]),
                        "gain": round(sum(x["gain"] for x in moves) + extra, 1), "speed": sum(x["mod"]["speed"] - (x["old"]["speed"] if x["old"] else 0) for x in moves),
                        "sets": sorted(done(after) - done(before)), "lost": sorted(done(before) - done(after)), "cost": sum(x["cost"] for x in moves), "use": summary(char["id"], meta)})
    return {"swaps": out, "reserve": len(reserve), "available": sum(len(c["mods"]) for c in reserve) + len(loose), "loose": len(loose)}

"""Usages des meilleurs joueurs et échanges de modules conseillés. Fonctions pures."""
import mods as m

# Légendes galactiques connues, complétées par la catégorie lue dans les données du jeu.
LEGENDS = {"GLREY", "SUPREMELEADERKYLOREN", "GRANDMASTERLUKE", "SITHPALPATINE", "JEDIMASTERKENOBI", "LORDVADER", "JABBATHEHUTT", "GLLEIA", "GLAHSOKATANO", "GLHONDO"}
ENOUGH = 10       # exemples nécessaires pour croire l'usage d'un personnage
PRIMARY = 15      # une stat principale idéale vaut 15 de vitesse...
PRIMARY_FAST = 8  # ... mais 8 pour un personnage que les meilleurs joueurs rendent très rapide : chez lui la vitesse passe avant
FAST = (80, 130)  # vitesse donnée par les modules : début et fin du passage de l'une à l'autre
ARROW = 30         # une flèche à vitesse en donne 30 : aucun bonus d'ensemble ne le compense
EXTRA = 1 / 2.1     # valeur en vitesse d'un point de note : 1 de vitesse en vaut 2,1
WORTH = {2: 6, 4: 15}  # ensemble complet le plus utilisé, selon sa taille
KEEP = 0.9        # avance du module déjà en place : un échange doit rapporter au moins 1
NEWS = 3            # un personnage terminé ne se rouvre que pour un module nouveau ou amélioré qui rapporte au moins autant
KEEP_FAV = 0.2    # à valeur égale, un module de la réserve passe avant celui d'un autre favori
SIX = 2             # une stat principale de Type VI est plus forte : +2 de vitesse pour une flèche
PASSES = 12  # tours de calcul au maximum ; quelques-uns suffisent
SIZES = {kind: size for kind, (_, size) in m.SETS.items()}


# ---------- Usages ----------
def tally(meta, units):
    """Ajoute un joueur aux totaux. Seuls des nombres par personnage sont gardés, aucun nom."""
    for char in m.read_roster(units):
        if char["gear"] < m.STRONG or len(char["mods"]) != 6 or any(x["dots"] < 5 for x in char["mods"]):
            continue
        t = meta.setdefault(char["id"], {"n": 0, "speed": 0, "primary": {}, "sets": {}, "combos": {}, "rolls": {}})
        t["n"] += 1
        for x in char["mods"]:
            slot = t["primary"].setdefault(str(x["slot"]), {})
            slot[str(x["primary"])] = slot.get(str(x["primary"]), 0) + 1
            if x["slot"] != m.ARROW:
                t["speed"] += m.speed_of(x)
            for stat, _, rolls in x["stats"]:
                if stat != m.SPEED:
                    t["rolls"][str(stat)] = t["rolls"].get(str(stat), 0) + rolls
        counts = count_sets(char["mods"])
        combo = ",".join(str(kind) for kind, size in SIZES.items() for _ in range(counts[kind - 1] // size))
        t["combos"][combo] = t["combos"].get(combo, 0) + 1
        for kind, size in SIZES.items():
            if counts[kind - 1] >= size:
                t["sets"][str(kind)] = t["sets"].get(str(kind), 0) + 1


def shares(counts):
    top = max(counts.values(), default=0)
    return {int(k): v / top for k, v in counts.items()} if top else {}


def profile(ident, meta):
    """Poids de chaque choix pour un personnage, entre 0 et 1. None sans assez d'exemples."""
    t = meta.get(ident)
    if not t or t["n"] < ENOUGH:
        return None
    low, high = FAST
    fast = min(1, max(0, (demand(ident, meta) - low) / (high - low)))
    return {"n": t["n"], "main": PRIMARY + (PRIMARY_FAST - PRIMARY) * fast, "speed": round(t["speed"] / t["n"]), "primary": {int(s): shares(c) for s, c in t["primary"].items()},
            "sets": shares(t["sets"]), "rolls": shares(t["rolls"])}


def summary(ident, meta):
    """Ce qu'utilisent les meilleurs joueurs, en pourcentage, pour l'affichage."""
    t = meta.get(ident)
    if not t or t["n"] < ENOUGH:
        return None
    best = lambda counts, count, key=int: sorted(((key(k), round(100 * v / t["n"])) for k, v in counts.items() if v * 100 >= t["n"]), key=lambda x: -x[1])[:count]
    rolls = sorted(((int(k), round(v / t["n"], 1)) for k, v in t["rolls"].items()), key=lambda x: -x[1])[:4]
    return {"n": t["n"], "speed": round(t["speed"] / t["n"]), "sets": best(t["sets"], 5), "combos": best(t.get("combos", {}), 4, lambda k: [int(x) for x in k.split(",") if x]),
            "primary": {int(s): best(c, 4) for s, c in t["primary"].items()}, "rolls": rolls}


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
    return {"n": use["n"] if use else 0, "main": PRIMARY_FAST if goal == "speed" else PRIMARY, "goal": goal, "rolls": wish["rolls"], "sets": wish["sets"], "primary": {**base, m.ARROW: {m.SPEED: 1}, **wish["primary"]}}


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
        total += (ARROW if mod["slot"] == m.ARROW else use["main"]) * use["primary"].get(mod["slot"], {}).get(mod["primary"], 0)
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
    mods = list(mods)
    return tuple(sum(x["set"] == kind for x in mods) for kind in range(1, 9))


def in_sets(counts):
    """Nombre de modules qui servent à un ensemble complet."""
    return sum(counts[kind - 1] // size * size for kind, size in SIZES.items())


def fits(mod, char):
    return mod["dots"] < 6 or (char["gear"] >= m.STRONG and char["stars"] == 7)


def best_six(char, pool, worth, use, mine, later, full, must=0):
    """Meilleure combinaison de six modules, ensembles compris (programmation dynamique sur le nombre de pièces par ensemble).
    pool : modules disponibles ; worth : leur valeur pour ce personnage ; mine : les siens ; later : ceux de favoris moins importants."""
    best = {}
    for key, mod in pool.items():
        if not fits(mod, char):
            continue
        value, options = worth(key) + (KEEP + KEEP_FAV if key in mine else 0 if key in later else KEEP_FAV), best.setdefault(key[1], {})
        if mod["set"] not in options or (value, key) > options[mod["set"]]:
            options[mod["set"]] = (value, key)
    states = {(0,) * 8: (0.0, ())}
    for options in best.values():
        after = {}
        for counts, (total, keys) in states.items():
            for kind, (value, key) in options.items():
                new = counts[:kind - 1] + (counts[kind - 1] + 1,) + counts[kind:]
                if new not in after or total + value > after[new][0]:
                    after[new] = (total + value, keys + (key,))
        states = after
    if must:  # essai avec un ensemble imposé
        states = {c: v for c, v in states.items() if c[must - 1] >= SIZES[must]}
    # full : le plus possible de modules dans un ensemble complet (les six en général), quel que soit l'ensemble.
    most = max((in_sets(c) for c in states), default=0) if full else 0
    return set(max(((total + set_value(counts, use), keys) for counts, (total, keys) in states.items() if in_sets(counts) >= most), default=(0, ()))[1])


HIT = 4.5  # vitesse moyenne d'un tirage, entre 3 et 6


def hunt(ranked, held, mods, uses):
    """Emplacements faibles une fois les échanges faits, et module de la réserve à tenter d'améliorer pour les remplir."""
    spare, out = set(mods) - set().union(*held.values()), []
    for char in ranked:
        use, now = uses[char["id"]], {k[1]: mods[k] for k in held[char["id"]]}
        for slot in m.SLOTS:
            old = now.get(slot)
            suits = old and old["dots"] >= 5 and slot == m.ARROW and use and use["primary"].get(slot, {}).get(old["primary"], 0) >= 0.3
            if suits or not m.poor(slot, old):  # certains personnages préfèrent une flèche à attaque
                continue
            level, found = m.speed_of(old) if old and old["dots"] >= 5 else 0, []
            for key in spare:
                mod = mods[key]
                if key[1] != slot or slot == m.ARROW or mod["dots"] != 5 or mod["tier"] == 5 or m.poor(slot, mod):
                    continue
                step, wanted = m.next_step({**mod, "dots": 5}, char["gear"]), use["primary"].get(slot, {}) if use else {}
                rolls = {stat: r for stat, _, r in mod["stats"]}
                if step and step["kind"] == "extra" or m.speed_of(mod) + HIT < level + 2 or slot in (4, 5, 6) and wanted and wanted.get(mod["primary"], 0) < 0.3:
                    continue
                found.append((m.speed_of(mod), -mod["tier"], key, sum(r < m.MAX_ROLLS for r in rolls.values()) if len(rolls) == 4 else 0))
            item = {"id": char["id"], "slot": slot, "speed": level if old else None, "primary": old and old["primary"]}
            if found:
                _, _, key, odds = max(found)
                spare.discard(key)
                item["try"] = {"from": key[0], "mod": {**mods[key], "speed": m.speed_of(mods[key]), "grade": m.grade(mods[key])}, "odds": odds,
                               "text": ("Monter au niveau 15, puis améliorer en " if mods[key]["level"] < 15 else "Améliorer en ") + m.COLORS[mods[key]["tier"]]}
            out.append(item)
    return out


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


def stamp(mod):
    """État d'un module : il change quand le module est amélioré."""
    return [mod["dots"], mod["tier"], mod["level"], sum(rolls for _, _, rolls in mod["stats"])]


def advise(roster, favorites, meta, legends, full=False, goals={}, loose=(), kept=(), seen={}):
    """favorites : du plus important au moins important. Comme dans Mods Optimizer, le premier choisit parmi tous les modules,
    y compris ceux des favoris suivants, puis le deuxième parmi ce qui reste, et ainsi de suite.
    On recalcule jusqu'à ce que les modules abandonnés ne changent plus : faire les échanges dans l'ordre n'en fait pas apparaître d'autres.
    kept : personnages terminés. Personne ne prend leurs modules, et eux ne regardent que les modules absents de seen (nouveaux ou améliorés)."""
    chars, legends = {c["id"]: c for c in roster}, LEGENDS | set(legends)
    ranked = [chars[f] for f in favorites if f in chars]
    reserve = [c for c in roster if c["id"] not in favorites]
    mods = {(c["id"], x["slot"]): x for c in roster for x in c["mods"]}
    mods |= {("", x["slot"], x["id"]): {**x, "cost": 0} for x in loose}  # inventaire : aucun propriétaire, rien à payer pour les retirer
    start = {c["id"]: {(c["id"], x["slot"]) for x in c["mods"]} for c in ranked}
    free = set(mods) - set().union(*start.values())
    kept = {i for i in kept if i in start}
    shut = set().union(*(start[i] for i in kept))
    fresh = {k for k in free if mods[k].get("id") and seen.get(mods[k]["id"]) != stamp(mods[k])}
    uses = {c["id"]: aim(profile(c["id"], meta), goals.get(c["id"])) for c in ranked}
    notes = {}

    def worth(char, key):
        if (char["id"], key) not in notes:
            notes[char["id"], key] = note(mods[key], uses[char["id"]], mods.get((char["id"], key[1])))
        return notes[char["id"], key]

    released = set()  # modules que les favoris abandonnent : ils ne coûtent plus rien à prendre
    for _ in range(PASSES):
        held, taken, wants = {}, set(), {}
        for rank, char in enumerate(ranked):
            ident = char["id"]
            mine = start[ident] - taken
            later = set().union(*(start[c["id"]] for c in ranked[rank + 1:])) - released - (shut - start[ident])
            pool = {k: mods[k] for k in sorted((free | released | later | mine) - taken)}
            if ident in kept:
                worn = {k[1] for k in mine}  # un emplacement vide accepte aussi les modules déjà vus
                near = {k: mods[k] for k in sorted({k for k in (free | released) - taken if k in fresh or k[1] not in worn} | mine)}
                held[ident] = best_six(char, near, lambda k: worth(char, k), uses[ident], mine, set(), full)
                total = lambda keys: sum(worth(char, k) for k in keys) + set_value(count_sets(mods[k] for k in keys), uses[ident])
                if total(held[ident]) - total(mine) < NEWS:
                    held[ident] = mine
            else:
                held[ident] = best_six(char, pool, lambda k: worth(char, k), uses[ident], mine, later, full)
            top = max(uses[ident]["sets"], key=uses[ident]["sets"].get, default=0) if uses[ident] else 0
            if top and count_sets(mods[k] for k in held[ident])[top - 1] < SIZES[top]:
                wants[ident] = (top, pool, mine, later)
            taken |= held[ident]
        left = set().union(*(start[i] - held[i] for i in held))
        if left == released:
            break
        released = left
    kyber = {c["id"]: summary(c["id"], meta) for c in ranked}

    def weigh(char, keys, mine, later):
        """Détail d'une combinaison, en points de vitesse : vitesse réelle, stats principales, autres stats, autres ensembles, module à déplacer."""
        use, chosen = uses[char["id"]], [mods[k] for k in keys]
        fast = sum(m.speed_of(x) + (30 + SIX * (x["dots"] == 6)) * (x["slot"] == m.ARROW and x["primary"] == m.SPEED) for x in chosen)
        sets, bonus = count_sets(chosen), WORTH[4] * (count_sets(chosen)[3] >= 4)
        main = sum(use["main"] * use["primary"].get(x["slot"], {}).get(x["primary"], 0) for x in chosen if x["slot"] != m.ARROW)
        value = sum(worth(char, k) for k in keys)
        return {"speed": fast + bonus, "main": main, "rest": value - fast - main, "sets": set_value(sets, use) - bonus,
                "move": sum(KEEP + KEEP_FAV if k in mine else 0 if k in later else KEEP_FAV for k in keys)}

    for ident, (top, pool, mine, later) in wants.items():  # pourquoi l'ensemble préféré des meilleurs joueurs n'est pas proposé
        if kyber[ident]:
            char = chars[ident]
            other = best_six(char, pool, lambda k, c=char: worth(c, k), uses[ident], mine, later, full, top)
            want = {"set": top, "possible": bool(other)}
            if other:
                a, b = weigh(char, held[ident], mine, later), weigh(char, other, mine, later)
                want["diff"] = {k: round(b[k] - a[k]) for k in a}
                want["mods"] = [{"from": k[0], "mod": {**mods[k], "speed": m.speed_of(mods[k]), "grade": m.grade(mods[k])}} for k in sorted(other, key=lambda k: k[1])]
            kyber[ident]["want"] = want
    out = []
    for rank, char in enumerate(ranked):
        use, now, chosen = uses[char["id"]], {x["slot"]: x for x in char["mods"]}, held.get(char["id"], start[char["id"]])
        moves = []
        for key in chosen - start[char["id"]]:
            mod, old = mods[key], now.get(key[1])
            gain = note(mod, use, old) - (note(old, use, old) if old else 0)
            moves.append({"slot": key[1], "from": key[0], "mod": {**mod, "speed": m.speed_of(mod), "grade": m.grade(mod)}, "old": old and {**old, "speed": m.speed_of(old), "grade": m.grade(old)},
                          "gain": round(gain, 1), "step": m.next_step(mod, char["gear"]), "cost": mod["cost"] + (old["cost"] if old else 0)})
        if moves:
            before, after = count_sets(char["mods"]), count_sets([mods[k] for k in chosen])
            extra = set_value(after, use) - set_value(before, use)
            done = lambda counts: {k for k in SIZES if counts[k - 1] // SIZES[k]}
            out.append({"id": char["id"], "rank": rank + 1, "legend": char["id"] in legends, "moves": sorted(moves, key=lambda x: (-x["gain"], x["slot"])),
                        "gain": round(sum(x["gain"] for x in moves) + extra, 1), "speed": sum(x["mod"]["speed"] - (x["old"]["speed"] if x["old"] else 0) for x in moves),
                        "sets": sorted(done(after) - done(before)), "lost": sorted(done(before) - done(after)), "cost": sum(x["cost"] for x in moves), "use": kyber[char["id"]]})
    return {"swaps": out, "hunt": hunt(ranked, held, mods, uses) if ranked else [], "kyber": kyber, "reserve": len(reserve), "available": sum(len(c["mods"]) for c in reserve) + len(loose), "loose": len(loose)}

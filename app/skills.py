"""Où poser les zêtas et les omicrons : capacités du jeu, notes de la communauté, usages des meilleurs joueurs. Fonctions pures."""
import csv
import io
import re
import unicodedata
from difflib import SequenceMatcher

KINDS = ("zeta", "omicron")
TIERS = {"KYBER": 5, "BESKAR": 4, "AURODIUM": 3, "CHROMIUM": 2, "BRONZIUM": 1, "CARBONITE": 0}
RANK = 2        # place dans l'équipe : le premier gagne jusqu'à 2 niveaux de note sur le dernier
USED = 1        # part des meilleurs joueurs qui l'ont posé : départage deux capacités de même note
UNRATED = {"zeta": 2, "omicron": 4}  # note estimée par l'usage seul ; presque tous les zêtas sont posés, leur usage prouve peu
LATER = 0.3     # le document numérote les capacités d'un personnage : (1) avant (2)
WEAK = 1.5      # personnage sous l'équipement 12 : l'équiper compte davantage
SAME, CLOSE = 0.8, 0.75  # ressemblance demandée entre deux noms de personnage, de capacité
# Où un omicron est actif : libellé, groupe du filtre.
MODES = {2: ("Combats contre l'ordinateur", "other"), 3: ("Combats entre joueurs", "gac"), 4: ("Raids", "other"), 5: ("Bataille de territoire", "tb"), 6: ("Bataille de territoire, missions secrètes", "tb"),
         7: ("Bataille de territoire", "tb"), 8: ("Guerre de territoire", "tw"), 9: ("Grande Arène", "gac"), 10: ("Guerre de territoire", "tw"), 11: ("Conquête", "other"), 12: ("Défis galactiques", "other"),
         13: ("Événements", "other"), 14: ("Grande Arène 3 contre 3", "gac"), 15: ("Grande Arène 5 contre 5", "gac"), 16: ("Défis galactiques 3 contre 3", "other"), 17: ("Défis galactiques 5 contre 5", "other")}


# ---------- Lecture ----------
def table(skills, abilities):
    """Capacités qui ont un zêta ou un omicron. Un joueur l'a posé quand son niveau atteint la place de ce palier."""
    by_id, out = {a["id"]: a for a in abilities}, {}
    for skill in skills:
        found = {}
        for kind, flag in (("zeta", "isZetaTier"), ("omicron", "isOmicronTier")):
            for place, tier in enumerate(skill.get("tier") or []):
                if tier.get(flag):
                    texts = (by_id.get(skill.get("abilityReference")) or {}).get("tier") or []
                    found[kind] = {"tier": place, "level": int(tier.get("requiredUnitLevel") or 1), "text": texts[place].get("upgradeDescKey", "") if place < len(texts) else ""}
        if found:
            out[skill["id"]] = {**found, "mode": skill.get("omicronMode") or 0, "name": (by_id.get(skill.get("abilityReference")) or {}).get("nameKey", "")}
    return out


def text_keys(skills):
    return {k for x in skills.values() for k in (x["name"], *(x[kind]["text"] for kind in KINDS if kind in x)) if k}


def notes(text):
    """Notes d'un onglet du document : [personnage, capacité, note, ordre]. Les niveaux y sont en colonnes (zêtas) ou en lignes (omicrons)."""
    label = lambda cell: (cell.split() or [""])[0].upper() if " - " not in cell else ""
    heads, row_tier, out = {}, None, []
    for row in csv.reader(io.StringIO(text)):
        found = {i: TIERS[label(c)] for i, c in enumerate(row) if label(c) in TIERS}
        if len(found) > 1:
            heads = found
            continue
        if 0 in found:
            row_tier = found[0]
        for i, cell in enumerate(row):
            char, sep, ability = " ".join(cell.split()).partition(" - ")
            tier = max(((k, v) for k, v in heads.items() if k <= i), default=(0, None))[1] if heads else row_tier
            if not sep or tier is None:
                continue
            order = re.search(r"\(\s*(\d+)\s*\)", ability)
            ability = re.sub(r"\s*\((?:\s*\d+\s*|TBD[^)]*)\)", "", ability).strip()
            if ability:
                out.append([char.strip(), ability, tier, int(order[1]) if order else 1])
    return out


def tally(meta, units):
    """Ajoute un joueur : pour chaque capacité, combien de joueurs à chaque niveau. Le niveau 0 n'est pas transmis."""
    for u in units:
        if u.get("relic"):
            for skill in u.get("skill") or []:
                levels = meta.setdefault(f"{u['definitionId'].split(':')[0]}/{skill['id']}", {})
                tier = str(skill.get("tier") or 0)
                levels[tier] = levels.get(tier, 0) + 1


# ---------- Notes ----------
def bare(name):
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in unicodedata.normalize("NFD", name.lower()) if not unicodedata.combining(c)))


def alike(a, b):
    """Ressemblance de deux noms de personnage. Une forme courte ou complétée se reconnaît, moins bien qu'un nom identique."""
    if a == b:
        return 1
    if min(len(a), len(b)) > 3 and (a in b or b in a):
        return 0.9 + 0.05 * min(len(a), len(b)) / max(len(a), len(b))
    return min(0.89, SequenceMatcher(None, a, b).ratio())


def match(entries, owned):
    """Note de chaque capacité. owned : {(personnage, capacité): (nom anglais du personnage, nom anglais de la capacité)}."""
    listed = [(bare(c), bare(a), tier, order) for c, a, tier, order in entries]
    by_ability, shared, out, used = {}, {}, {}, set()
    for n, x in enumerate(listed):
        by_ability.setdefault(x[1], []).append(n)
    for _, ability in owned.values():
        shared[bare(ability)] = shared.get(bare(ability), 0) + 1
    for key, (char, ability) in owned.items():
        near = max(((alike(listed[n][0], bare(char)), -n) for n in by_ability.get(bare(ability), [])), default=(0, 0))
        # Surnom inconnu (« Dr. Aphra ») : un nom de capacité unique des deux côtés suffit.
        alone = len(by_ability.get(bare(ability), [])) == 1 and shared[bare(ability)] == 1 and near[0] > 0.3
        if near[0] >= SAME or alone:
            out[key] = listed[-near[1]][2:]
            used.add(-near[1])
    for key, (char, ability) in owned.items():  # fautes de frappe : même personnage, nom de capacité proche
        if key not in out:
            near = max(((SequenceMatcher(None, x[1], bare(ability)).ratio(), -n) for n, x in enumerate(listed) if n not in used and alike(x[0], bare(char)) >= 0.85), default=(0, 0))
            if near[0] >= CLOSE:
                out[key] = listed[-near[1]][2:]
                used.add(-near[1])
    return out


# ---------- Conseils ----------
def share(levels, place):
    """Part des joueurs qui possèdent la capacité et ont atteint ce palier. None sans assez d'exemples."""
    total = sum(levels.values())
    return sum(n for tier, n in levels.items() if int(tier) >= place) / total if total >= 10 else None


def advise(units, ranked, skills, rated, meta, english, words):
    """Zêtas et omicrons à poser, le plus utile en premier. english : noms anglais des personnages. words : textes du jeu, {langue: {clé: texte}}."""
    place, out = {ident: n for n, ident in enumerate(ranked)}, {}
    for kind in KINDS:
        owned = {(u["id"], i): (english.get(u["id"], ""), words["en"].get(skills[i]["name"], "")) for u in units for i in u.get("skills") or {} if kind in skills.get(i, {})}
        scores, found = match(rated.get(kind) or [], owned), []
        for u in units:
            for ident, tier in (u.get("skills") or {}).items():
                x = skills.get(ident, {})
                if kind not in x or tier >= x[kind]["tier"]:
                    continue
                used, note = share(meta.get(f"{u['id']}/{ident}", {}), x[kind]["tier"]), scores.get((u["id"], ident))
                value = note[0] + USED * (used or 0) - LATER * (note[1] - 1) if note else UNRATED[kind] * (used or 0)
                if u["id"] in place:
                    value += RANK * (1 - place[u["id"]] / len(ranked))
                if u["gear"] < 12:
                    value -= WEAK
                before = kind == "omicron" and "zeta" in x and tier < x["zeta"]["tier"] <= x[kind]["tier"]
                level = u.get("level", 85)
                found.append({"unit": u["id"], "skill": ident, "name": words["fr"].get(x["name"], "") or words["en"].get(x["name"], "") or ident, "text": words["fr"].get(x[kind]["text"], ""),
                              "team": u["id"] in place, "note": note[0] if note else None, "used": None if used is None else round(100 * used), "steps": x[kind]["tier"] - tier, "zeta": before,
                              "level": x[kind]["level"] if level < x[kind]["level"] else 0, "now": level, "gear": u["gear"], "relic": u["relic"], "value": round(value, 2),
                              **(dict(zip(("mode", "group"), MODES.get(x["mode"], ("Tous les modes", "all")))) if kind == "omicron" else {})})
        done = sum(tier >= skills[i][kind]["tier"] for u in units if u["id"] in place for i, tier in (u.get("skills") or {}).items() if kind in skills.get(i, {}))
        # Un niveau trop bas bloque tout : ces capacités passent en dernier.
        out[kind] = {"list": sorted(found, key=lambda f: (not f["team"], bool(f["level"]), -f["value"], f["unit"], f["skill"])), "done": done, "rated": len(scores), "total": len(owned)}
    return out

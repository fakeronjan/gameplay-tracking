"""Combine every platform into one row per game, plus one list of every unlock.

Runs after update.py (and locally after build_frozen.py). Reads docs/data/{psn,
xbox,steam,switch,miiverse}.json and config/game_merges.json; writes
docs/data/games.json and docs/data/unlocks.json.

Same game = one row. Entries join when:
  1. Sony links them (a PSN play-time record and its trophy lists), or
  2. their titles match once edition and platform labels are removed, or
  3. config/game_merges.json says so ("merge": groups of entry ids).
config/game_merges.json can also keep auto-matched entries apart ("split") and
set a row's display name ("names").
"""

import json
import math
import re
from collections import defaultdict
from difflib import SequenceMatcher
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).parent
# Hours for games no platform recorded hours for (PS3, Vita, Xbox 360), from their days with a
# trophy or achievement (fit 2026-11-12 on games with real hours; leave-one-out backtests):
#   most games: hours = 0.754 x days^1.48 (145 games; typical miss 1.96x vs 2.62x for a flat
#     rate), straight-line past 28 days, the most in the fit, so it can't run away
#   sports: 2.54 h per day (flat beat a per-series rate: 1.75x vs 2.06x, as hours within a series
#     swing too much, FIFA 15 183 h on 6 days vs FC 24 1.7 h on 1)
# Game lengths from HowLongToBeat were tested and added nothing on top (1.97x); not used.
UNLOCK_CURVE = (0.754, 1.48, 28)
SPORTS_HOURS_PER_UNLOCK_DAY = 2.54
SPORTS = re.compile(r"^(NBA|Madden|EA Sports|FIFA|MLB|NHL|NCAA|College Football|WWE|Top Spin|The BIGS|Fight Night|UFC|"
                    r"All Pro Football|Tiger Woods|PGA|Super Mega Baseball|Retro Bowl|Mutant Football|2010 FIFA)", re.I)


def hours_from_unlock_days(name, days):
    if SPORTS.search(name):
        return SPORTS_HOURS_PER_UNLOCK_DAY * days
    a, b, cap = UNLOCK_CURVE
    if days <= cap:
        return a * days ** b
    return a * cap ** b + a * b * cap ** (b - 1) * (days - cap)  # past the fit: its slope at the cap
DATA = HERE / "docs" / "data"
ET = ZoneInfo("America/New_York")

# Edition and platform labels that don't make a different game. Collections
# (Legendary Edition, Trilogy, Collection, Rare Replay) are NOT here: they stay
# separate from the games they bundle.
EDITION = re.compile(
    r"\b(remastered|remaster|complete edition|(?:the )?definitive edition|game of the year edition|goty edition|"
    r"enhanced edition|windows edition|special edition|for windows|for ios|director'?s cut|deluxe edition|standard edition|digital edition|"
    r"for nintendo switch|nintendo switch edition|ps4 (?:&|＆|and) ps5|ps4|ps5|"
    r"playstation ?[345]|xbox one|xbox series x ?\| ?s|xbox 360 edition|pc|trophies|trophy set)\b")


def load(name):
    return json.loads((DATA / name).read_text())


def clean(name):
    """Display form: no trademark symbols, no em-dashes, straight apostrophes."""
    name = re.sub(r"[™®©]", "", name).replace("’", "'")
    name = "".join(ROMAN.get(c, c) for c in name)
    return re.sub("\\s*[\u2014\u2013]\\s*", " - ", name).strip()


# Platform and trophy-system labels that platforms bolt onto a game's name
LABELS = re.compile(
    r"\s*(\((?:PlayStation\s*\d|PS\s*\d|PS Vita|Vita|Xbox One|Xbox Series X\|S|GER|EU|EUR|US|UK|JP)\)|"
    r"PS4\s*[&＆]\s*PS5|PS[345]|(?:for )?Xbox Series X ?\| ?S|Next Generation|\d+(?:st|nd|rd|th) Anniversary|Trophies|Trophy Set|Trophy pack\.?|Trophy)\s*$",
    re.I)
# All-caps words that are real acronyms or official all-caps names, kept as is
ACRONYMS = {"LEGO", "NCAA", "WWE", "MLB", "NBA", "NFL", "NHL", "UFC", "FIFA", "DOOM", "BIGS", "FPS", "HD", "DX", "UNO",
            "SNES", "KOTOR", "SOTN", "TMNT", "XCOM", "DCUO", "EA", "FC", "CE", "RPG", "NES", "UFO", "DLC", "PGA"}
ROMAN = {"Ⅰ": "I", "Ⅱ": "II", "Ⅲ": "III", "Ⅳ": "IV", "Ⅴ": "V", "Ⅵ": "VI", "Ⅶ": "VII", "Ⅷ": "VIII", "Ⅸ": "IX", "Ⅹ": "X"}


SMALL = {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to", "vs."}


def display(name):
    """A game's name as the page shows it: clean, labels removed, shouting toned down."""
    name = clean(name)
    while LABELS.search(name):
        name = LABELS.sub("", name).strip()
    name = re.sub(r"^EA SPORTS (?!FC\b|College Football\b)", "", name, flags=re.I)  # "EA SPORTS Madden NFL 27" = Madden NFL 27; FC and College Football keep it, it is their name
    words = re.findall(r"[A-Za-z][A-Za-z']*", name)
    shouting = sum(w.isupper() and len(w) > 1 for w in words) > len(words) / 2

    def calm(m):
        w = m.group(0)
        if w in ACRONYMS or re.fullmatch(r"[IVXLCDM]+", w) or (len(w) < 4 and not shouting):
            return w
        if shouting and w.lower() in SMALL and m.start() > 0:
            return w.lower()
        return w.capitalize()
    # An all-caps title gets every word calmed; a mixed title only its long all-caps words
    name = re.sub(r"(?<!-)\b[A-Z][A-Z']+\b(?!-)", calm, name)
    return re.sub(r"\bvs\.", "vs.", name, flags=re.I)


def key(name):
    """Matching form: lowercase, no punctuation, no edition or platform labels."""
    n = clean(name).lower()
    n = re.sub(r"\([^)]*\)", " ", n)
    n = EDITION.sub(" ", n)
    n = n.replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", n).strip()


def word_key(name):
    """key() with word order ignored: "Legendary Edition: Mass Effect" = "Mass Effect Legendary Edition"."""
    return " ".join(sorted(key(name).split()))


def display_name(entries):
    """Pick the row's name from its entries' names. Never drop a standalone number another
    variant has (College Football 25), prefer the base name over an edition label (The Witcher 3,
    not its Remastered store listing), then store names over trophy-list names, then the shortest."""
    def numbers(n):
        return set(re.findall(r"\b\d+\b", key(n)))
    nums = set().union(*(numbers(display(e["name"])) for e in entries))

    def score(e):
        n = display(e["name"])
        return (len(nums - numbers(n)), bool(EDITION.search(n.lower())), e["id"].startswith("psn:"), len(n), n)
    return display(min(entries, key=score)["name"])


def et_day(iso):
    if "T" not in iso:
        return iso[:10]
    if iso.endswith("Z") or "+" in iso[10:]:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(ET).date().isoformat()
    return iso[:10]  # already local time (Switch, Miiverse)


class Groups:
    """Union-find over entry ids."""

    def __init__(self):
        self.parent = {}

    def find(self, a):
        self.parent.setdefault(a, a)
        while self.parent[a] != a:
            self.parent[a] = self.parent[self.parent[a]]
            a = self.parent[a]
        return a

    def union(self, a, b):
        self.parent[self.find(a)] = self.find(b)


def model_days(first, end, pinned_end, n_days, p, cut=None, real=(), ev=None):
    """Chance of play on each day from first to end, for a record with n_days played there.
    First (and end, when it is a real last-played day) are played. The rest follow a launch burst
    + a burst before last played + a floor (shares and decay in config/nintendo_overrides.json
    "model", fit on dated play from other platforms), water-filled so no day goes above 1."""
    a, b = date.fromisoformat(first).toordinal(), date.fromisoformat(end).toordinal()
    L = b - a
    prob = [0.0] * (L + 1)
    prob[0] = 1.0
    if pinned_end:
        prob[L] = 1.0
    # Real play days in the span (screenshot days) are played
    real_t = sorted({date.fromisoformat(d).toordinal() - a for d in real} & set(range(1, L if pinned_end else L + 1)))
    for t in real_t:
        prob[t] = 1.0
    inner = [t for t in (range(1, L) if pinned_end else range(1, L + 1)) if t not in real_t]
    left = n_days - 1 - (1 if pinned_end else 0) - len(real_t)
    if left <= 0 or not inner:
        return a, prob
    ws, we = p["launch_share"], (p["end_share"] if pinned_end else 0.0)
    ts, te = p["tau_days"], p["tau_end"]
    w = {t: ws * math.exp(-t / ts) / ts + we * math.exp(-(L - t) / te) / te + (1 - ws - we) / L for t in inner}
    if real_t and ev:  # pull toward the real days: prior_weight x model + a kernel per real day
        tot = sum(w.values())
        w = {t: ev["prior_weight"] * x / tot for t, x in w.items()}
        bw = ev["bandwidth_days"]
        for s_ in real_t:
            k_ = {t: math.exp(-abs(t - s_) / bw) for t in inner}
            kt = sum(k_.values())
            for t in inner:
                w[t] += k_[t] / kt
    # cut = (day offset, days played up to and including it): an anchor splits the days in two
    parts = [(set(inner), left)]
    if cut:
        k, upto = cut
        before = {t for t in inner if t <= k}
        need = max(0.0, min(upto - 1, len(before)))  # day 0 is played and counts toward it
        parts = [(before, need), (set(inner) - before, max(0.0, left - need))]
    for free, left in parts:
        while left > 1e-9 and free:
            total = sum(w[t] for t in free)
            for t in free:
                prob[t] += w[t] / total * left
            left = sum(prob[t] - 1 for t in free if prob[t] > 1)
            for t in [t for t in free if prob[t] >= 1]:
                prob[t] = 1.0
                free.discard(t)
    return a, prob


def model_span(first, end, pinned_end, n_days, minutes, p, anchor=None, real=(), ev=None):
    """Modeled play by month, {"YYYY-MM": [days, minutes]}: days from model_days, minutes in
    proportion to them (times an early-session boost when the model has one). An anchor
    ({"by": date, "minutes": n} or {"by": date, "share": f}, config "anchors") fixes how much
    falls up to that date; the model shapes each side."""
    k = date.fromisoformat(anchor["by"]).toordinal() - date.fromisoformat(first).toordinal() if anchor else None
    cut = (k, anchor["share"] * n_days) if anchor and "share" in anchor else None
    a, prob = model_days(first, end, pinned_end, n_days, p, cut, real, ev)
    boost = [1 + p.get("early_hours_boost", 0) * math.exp(-t / p["tau_hours"]) for t in range(len(prob))]
    mw = [q * k_ for q, k_ in zip(prob, boost)]
    if anchor:  # minutes up to the anchor date: the anchor's share or count; the rest after
        upto = anchor["minutes"] if "minutes" in anchor else anchor["share"] * minutes
        b1, b2 = sum(mw[:k + 1]), sum(mw[k + 1:])
        mw = [x * (upto / b1 if t <= k else (minutes - upto) / b2 if b2 else 0) / (minutes or 1)
              for t, x in enumerate(mw)]
    mtotal = sum(mw) or 1
    out = {}
    for t, q in enumerate(prob):
        if not q:
            continue
        m = date.fromordinal(a + t).isoformat()[:7]
        cell = out.setdefault(m, [0.0, 0.0])
        cell[0] += q
        cell[1] += minutes * mw[t] / mtotal
    return {m: [round(d, 2), round(mi, 1)] for m, (d, mi) in sorted(out.items())}


def hours_span(first, last, minutes, p, real, ev, anchor=None):
    """A PlayStation, Steam, or Xbox play record's minutes by month, {"YYYY-MM": minutes}: real total
    and real first and last played, nothing recorded in between. Weights per day are the play model
    (launch burst, burst before last played, floor) plus one kernel per real play day (trophy or
    achievement days, first and last played), as Switch screenshot days work for Nintendo."""
    a, b = date.fromisoformat(first).toordinal(), date.fromisoformat(last).toordinal()
    L = b - a
    ws, we, ts, te = p["launch_share"], p["end_share"], p["tau_days"], p["tau_end"]
    w = [ws * math.exp(-t / ts) / ts + we * math.exp(-(L - t) / te) / te + (1 - ws - we) / L for t in range(L + 1)]
    tot = sum(w)
    w = [ev["prior_weight"] * x / tot for x in w]
    bw = ev["bandwidth_days"]
    for d in real:
        s_ = date.fromisoformat(d).toordinal() - a
        k = [math.exp(-abs(t - s_) / bw) for t in range(L + 1)]
        kt = sum(k)
        for t in range(L + 1):
            w[t] += k[t] / kt
    # An anchor ({"by": date, "minutes": n}, config game_merges "hours_anchors") fixes how much of
    # the total falls on or before a day: each side keeps the model's shape but is scaled to its share
    # Several anchors (a list) fix the running total at each of their days
    anchors = sorted((x for x in ([anchor] if isinstance(anchor, dict) else anchor or []) if first <= x["by"] < last),
                     key=lambda x: x["by"])
    cuts = [(date.fromisoformat(x["by"]).toordinal() - a, x["minutes"]) for x in anchors] + [(L, minutes)]
    scale, start, done = [0.0] * (L + 1), 0, 0
    for cut, upto in cuts:
        seg = sum(w[start:cut + 1])
        for t in range(start, cut + 1):
            scale[t] = (upto - done) / seg if seg else 0
        start, done = cut + 1, upto
    out = {}
    for t in range(L + 1):
        m = date.fromordinal(a + t).isoformat()[:7]
        out[m] = out.get(m, 0) + w[t] * scale[t]
    return {m: round(v, 1) for m, v in out.items() if v >= 0.05}


def modeled_last_day(first, end, pinned_end, modeled):
    """Where a record's span band ends: its last played day, or for an open end, the end of the
    last month the model gives at least a twentieth of a day."""
    if pinned_end:
        return end
    months = [m for m, (d, _) in modeled.items() if d >= 0.05]
    y, mo = map(int, months[-1].split("-"))
    nxt = date(y + (mo == 12), mo % 12 + 1, 1) - timedelta(days=1)
    return min(nxt.isoformat(), end)


def logged_by_day():
    """playtime_log.json as {entry id: {Eastern day: minutes}}. The daily refresh runs before dawn
    Eastern, so a snapshot before 9am counts as the day before."""
    logged = defaultdict(lambda: defaultdict(float))
    for x in load("playtime_log.json") if (DATA / "playtime_log.json").exists() else []:
        eid = {"steam": f"steam:{x['id']}", "psn": f"psn-played:{x['id']}"}.get(x["platform"])
        if not eid or not x.get("minutes_delta"):
            continue
        t = datetime.fromisoformat(x["time"].replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York"))
        day = (t.date() - timedelta(days=1) if t.hour < 9 else t.date()).isoformat()
        logged[eid][day] += x["minutes_delta"]
    return logged


def entries_and_unlocks(cfg=None):
    """Every per-platform entry, keyed by a stable id, and every dated unlock."""
    cfg = cfg if cfg is not None else json.loads((HERE / "config" / "game_merges.json").read_text())
    entries, unlocks, links = {}, [], []

    psn = load("psn.json")
    for cid, t in psn["titles"].items():
        eid = f"psn:{cid}"
        days = []
        for tr in t["trophies"]:
            days.append(et_day(tr["earned"]))
            unlocks.append({"entry": eid, "name": tr["name"], "detail": tr["detail"], "kind": tr["type"],
                            "rarity": tr["rarity"], "earned": tr["earned"], "icon": tr.get("icon"), "group": tr.get("group")})
        entries[eid] = {"family": "PlayStation", "platform": t["platform"].replace("PSVITA", "Vita"),
                        "name": t["name"], "days": days, "minutes": None, "art": t.get("icon"),
                        "earned": len(t["trophies"]), "total": sum(t["defined"].values())}
    for gamertag, acct in load("xbox.json")["accounts"].items():
        for tid, t in acct["titles"].items():
            eid = f"xbox:{gamertag}:{tid}"
            days = []
            for a in t["achievements"]:
                if a["earned"]:
                    days.append(et_day(a["earned"]))
                unlocks.append({"entry": eid, "name": a["name"], "detail": a["detail"], "kind": f"{a['gamerscore']}G",
                                "rarity": a["rarity"], "earned": a["earned"], "gamertag": gamertag, "icon": a.get("icon")})
            if t.get("last_played"):
                days.append(et_day(t["last_played"]))
            plat = "360" if "Xbox360" in t["devices"] and gamertag != "fakeronjan" else "Xbox"
            entries[eid] = {"family": "Xbox", "platform": plat, "name": t["name"], "days": days,
                            "minutes": t.get("minutes"), "earned": len(t["achievements"]),
                            "total": t["achievements_total"], "gamertag": gamertag, "art": t.get("image")}

    for appid, g in load("steam.json")["games"].items():
        eid = f"steam:{appid}"
        ach = g["achievements"] or {}
        days = [et_day(a["earned"]) for a in ach.get("earned", [])]
        if g["last_played"] and g["minutes"]:
            days.append(et_day(g["last_played"]))
        for a in ach.get("earned", []):
            unlocks.append({"entry": eid, "name": a["name"], "detail": a["detail"], "kind": "achievement",
                            "rarity": a["rarity"], "earned": a["earned"], "icon": a.get("icon")})
        entries[eid] = {"family": "Steam", "platform": "PC", "name": g["name"], "days": days,
                        "minutes": g["minutes"] or None, "earned": len(ach.get("earned", [])) if ach else None,
                        "total": ach.get("total"),
                        "art": f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/header.jpg"}

    # RetroAchievements (emulated play): its own platform, never the original console (Ronjan 2026-12-12)
    # A subset (extra achievements for a game, "Super Mario World [Subset - Bonus]") joins its parent
    # game's entry: its unlocks and days count there, but not its play time, which RetroAchievements
    # records for the same sessions as the parent's (Ronjan 2026-12-12)
    ra_games = load("retroachievements.json")["games"] if (DATA / "retroachievements.json").exists() else {}
    for gid, g in sorted(ra_games.items(), key=lambda kv: bool(kv[1].get("parent") in ra_games)):
        sub = g.get("parent") in ra_games
        eid = f"ra:{g['parent'] if sub else gid}"
        days = [et_day(a["earned"]) for a in g["earned"]]
        if g["last_played"]:
            days.append(et_day(g["last_played"]))
        for a in g["earned"]:
            # Both modes count (Ronjan 2026-12-12); a hardcore unlock shows "Hardcore" as its type
            unlocks.append({"entry": eid, "name": a["name"], "detail": a["detail"],
                            "kind": "hardcore" if a["hardcore"] else "achievement",
                            "rarity": a["rarity"], "earned": a["earned"], "icon": a["icon"]})
        if sub:
            e = entries[eid]
            e["days"] += days
            e["earned"] += len(g["earned"])
            e["total"] = (e["total"] or 0) + (g["total"] or 0)
            continue
        entries[eid] = {"family": "RetroAchievements", "platform": "RetroAchievements", "console": g["console"],
                        "name": g["name"], "days": days, "minutes": g["minutes"], "earned": len(g["earned"]),
                        "total": g["total"], "art": g.get("art")}

    # Play days only camera photos show (config/camera_shots.json play_days, Ronjan 2026-12-28)
    for eid, days in json.loads((HERE / "config" / "camera_shots.json").read_text()).get("play_days", {}).items():
        if eid not in entries:
            raise SystemExit(f"config/camera_shots.json play_days names {eid}, which has no play record")
        entries[eid]["days"] += days

    for name, g in load("switch.json")["games"].items():
        entries[f"switch:{g['ids'][0]}"] = {"family": "Nintendo", "platform": ", ".join(g.get("consoles", ["Switch"])), "name": name,
                                     "days": [c["time"][:10] for c in g["captures"]], "minutes": None,
                                     "earned": None, "total": None, "art": g.get("art"),
                                     # Videos count as days played, never in the screenshot count
                                     "captures": sum(1 for c in g["captures"] if not c.get("video"))}

    # Nintendo play history: hours and days played from Nintendo's own records, but only first and
    # last played as dates. Switch records join their screenshot entry by title id.
    shot_entry = {}
    for name, g in load("switch.json")["games"].items():
        for sid in g["ids"]:
            shot_entry[sid] = f"switch:{g['ids'][0]}"
    names = json.loads((HERE / "config" / "switch_game_names.json").read_text())
    by_title = {v["title_id"].lower(): shot_entry[k] for k, v in names.items() if v.get("title_id") and k in shot_entry}
    # From days_logged_from on, nintendo_days.json has each day's minutes per game (real dates);
    # before it, a record's remaining days and minutes are spread over its first-to-last span by
    # the play model (model_span)
    ncfg = json.loads((HERE / "config" / "nintendo_overrides.json").read_text())
    start = ncfg["days_logged_from"]
    day_before_start = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
    day_log = defaultdict(dict)
    for day, games in (load("nintendo_days.json") if (DATA / "nintendo_days.json").exists() else {}).items():
        if day >= start:
            for tid, m in games.items():
                day_log[tid][day] = m
    # Days a game was opened only to read its achievement list don't count as play (Ronjan 2026-12-27)
    check_days = json.loads((HERE / "config" / "achievement_shots.json").read_text())["check_days"]
    for tid, t in load("nintendo.json")["titles"].items():
        eid = f"nintendo:{tid}"
        t = dict(t)
        # Only days in the daily log change anything. A check day can reach the log late, or
        # never (a launch too short for Nintendo to count): it applies whenever it's logged
        skip = set(check_days.get(eid, {})) & set(day_log.get(tid, {}))
        if skip:
            t["days_played"] -= len(skip)
            t["minutes"] = (t["minutes"] or 0) - sum(day_log[tid].pop(d) for d in skip)
        # 3DS and Wii U records are whole days stamped midnight UTC: the day as is, no time zone shift
        whole_day = t["platform"] in ("3DS", "Wii U")
        first, last = ((t[k][:10] if whole_day else et_day(t[k])) if t[k] else None for k in ("first_played", "last_played"))
        fix = ncfg.get("first_played", {}).get(tid)
        if fix:  # first-played lost to the 3DS clock reset: release day; anything earlier is reset-clock too
            first = fix["date"]
            if fix.get("last_unknown") or (last and last < first):
                last = None
        logged = day_log.get(tid, {})
        rest_days = max(0, t["days_played"] - len(logged))
        rest_minutes = max(0, (t["minutes"] or 0) - sum(logged.values()))
        # The span the model spreads over: first played to last played (or the day before daily
        # tracking began, when play continued past it; or open-ended when last played is unknown)
        pinned_end = bool(last and last < start)
        if first and first < start:
            if pinned_end:
                end = last
            elif last:
                end = day_before_start
            else:
                end = min(day_before_start, (date.fromisoformat(first) + timedelta(days=ncfg["model"]["open_end_days"])).isoformat())
            modeled = model_span(first, end, pinned_end, rest_days, rest_minutes,
                                 {**ncfg["model"], **ncfg.get("model_overrides", {}).get(tid, {})},
                                 ncfg.get("anchors", {}).get(tid),
                                 entries[by_title[tid]]["days"] if tid in by_title else (), ncfg.get("evidence")) if first < end else None
        else:
            modeled = None
        span = [first, modeled_last_day(first, end, pinned_end, modeled)] if modeled else None
        dated = sorted({d for d in (first, last) if d and d < start} | set(logged))
        if modeled:
            day_minutes = dict(logged)
        else:  # nothing to spread over: its pre-tracking minutes go evenly on its dated days before tracking
            before = [d for d in dated if d < start]
            day_minutes = {**{d: rest_minutes / len(before) for d in before}, **logged} if before else dict(logged)
        entries[eid] = {"family": "Nintendo", "platform": t["platform"], "name": t["name"],
                        "days": dated, "minutes": t["minutes"] or None,
                        "earned": None, "total": None, "art": t.get("image"),
                        "days_played": t["days_played"], "family_play": tid in ncfg["family_play"],  # config, so a change needs no refetch
                        "span": span, "span_days": rest_days if modeled else 0,
                        # Modeled play by month: [days, minutes], for the years and the span band
                        "modeled": modeled,
                        "day_minutes": {d: round(m) for d, m in day_minutes.items()}}
        if tid in by_title:
            links.append((eid, by_title[tid]))

    # Zelda Notes medals (Ocarina of Time on Switch 2), read from screenshots by
    # build_zelda_notes.py: each earned tier is an unlock, and the list's progress counts all four
    # tiers of every medal, hidden ones included (Ronjan 2026-11-18: "33 of 88 🏅")
    if (DATA / "zelda_notes.json").exists():
        zn = load("zelda_notes.json")
        e = entries.get(zn["game_entry"])
        if e is None:
            raise SystemExit(f"zelda_notes.json names {zn['game_entry']}, which has no play record")
        for m in zn["medals"]:
            for t in m["tiers"]:
                if t["earned"]:
                    unlocks.append({"entry": zn["game_entry"], "name": f"{m['name']} ({t['tier']})",
                                    "detail": f"{m['stat']}: {t['threshold']}" if t["threshold"] else m["stat"],
                                    "kind": t["tier"].lower(), "rarity": None, "earned": t["earned"],
                                    "icon": t["icon"]})
        e["earned"] = sum(1 for m in zn["medals"] for t in m["tiers"] if t["earned"])
        e["total"] = 4 * len(zn["medals"])
        e["unlock_unit"] = "medals"

    # In-game achievement lists on Nintendo games, read from screenshots (config/nintendo_achievements.json,
    # Ronjan 2026-12-27): each earned tier is an unlock, like the Zelda Notes medals, and the total
    # counts every tier, earned or not
    n_ach = json.loads((HERE / "config" / "nintendo_achievements.json").read_text())
    for eid, lst in n_ach["lists"].items():
        e = entries.get(eid)
        if e is None:
            raise SystemExit(f"config/nintendo_achievements.json names {eid}, which has no play record")
        tiers = [(a, t) for a in lst["achievements"] for t in a["tiers"]]
        for a, t in tiers:
            if t["earned"]:
                unlocks.append({"entry": eid, "name": f"{a['name']} ({t['tier']})" if len(a["tiers"]) > 1 else a["name"],
                                "detail": "", "kind": "achievement", "rarity": None, "earned": t["earned"], "icon": t.get("icon")})
        e["earned"] = sum(1 for _, t in tiers if t["earned"])
        e["total"] = len(tiers)

    posts, art = defaultdict(list), {}
    for p in load("miiverse.json")["posts"]:
        posts[p["game"]].append(p["date"][:10])
        art[p["game"]] = art.get(p["game"]) or p.get("art")
    for name, days in posts.items():
        entries[f"miiverse:{name}"] = {"family": "Nintendo", "platform": "Wii U/3DS", "name": name,
                                       "days": days, "minutes": None, "earned": None, "total": None, "art": art[name]}

    # iOS: screenshots only (tools/build_ios.py, sorted by Ronjan 2026-11-18). A screenshot day
    # counts as a played day; no hours, except an estimate set in config/ios_games.json
    if (DATA / "ios.json").exists():
        for name, g in load("ios.json")["games"].items():
            mins = g.get("estimated_minutes")
            entries[f"ios:{name}"] = {"family": "Apple", "platform": "iOS", "name": name,
                                      "days": sorted({c["time"][:10] for c in g["captures"]}),
                                      "minutes": mins, "earned": None, "total": None, "art": g.get("art"),
                                      "captures": sum(1 for c in g["captures"] if "dup_of" not in c),
                                      **({"estimated": True, "estimated_from": ["iOS stats"]} if mins else {})}

    # In-game achievement lists read from iOS screenshots (config/ios_achievements.json): the
    # screenshots show which were earned but not when, so these unlocks have no date
    ios_ach = json.loads((HERE / "config" / "ios_achievements.json").read_text())
    for eid, lst in ios_ach["lists"].items():
        e = entries.get(eid)
        if e is None:
            raise SystemExit(f"config/ios_achievements.json names {eid}, which has no play record")
        for a in lst["achievements"]:  # in the game's own list order
            if a["earned"]:  # no day: the screenshots show only that it was earned (Ronjan 11/24: Earned "-")
                unlocks.append({"entry": eid, "name": a["name"], "detail": "", "kind": "achievement", "rarity": None,
                                "earned": None, "icon": None,
                                **({"earned_year": lst["year"]} if lst.get("year") else {})})
        e["earned"] = sum(1 for a in lst["achievements"] if a["earned"])
        e["total"] = len(lst["achievements"])

    # iOS Game Center: one-time import from Apple's data export (tools/build_game_center.py, picks in
    # config/game_center_games.json, Ronjan 2026-11-24). Days are launch-log days (10/2022 on),
    # achievement unlock days, and the last-played date. No hours: games with unlock days get the
    # same unlock-day estimate as PSN/Xbox/Steam (Ronjan 2026-11-24). No descriptions or icons.
    if (DATA / "game_center.json").exists():
        for name, g in load("game_center.json")["games"].items():
            eid = f"gc:{name}"
            for a in g["achievements"]:
                unlocks.append({"entry": eid, "name": a["name"], "detail": "", "kind": "achievement",
                                "rarity": None, "earned": a["earned"], "icon": None})
            days = {et_day(t) for t in g["launch_times"]} | {et_day(a["earned"]) for a in g["achievements"]} \
                | {et_day(g["last_played"])}
            entries[eid] = {"family": "Apple", "platform": "iOS", "name": name, "days": sorted(days),
                            "minutes": None, "earned": len(g["achievements"]) or None,
                            # No total: Apple's export only lists achievements with some progress, so
                            # its count is a floor (Tiny Wings: 10 listed, 30 in the game). The page shows
                            # the earned count alone (Ronjan 2026-11-27)
                            "total": None, "art": g.get("art")}

    # Meta Quest: one-time import from Meta's data export (tools/build_meta.py, picks in
    # config/meta_games.json). Days are first cloud-save days plus Beat Saber level visits; no hours
    if (DATA / "meta.json").exists():
        for name, g in load("meta.json")["games"].items():
            entries[f"meta:{name}"] = {"family": "Meta", "platform": "Quest", "name": name, "days": g["days"],
                                       "minutes": None, "earned": None, "total": None, "art": g.get("art")}

    # Games with no platform data that Ronjan wrote about: a row just for the post screenshots
    # (config/blog_shots.json; build_gallery.py puts the screenshots on the game page)
    blog = json.loads((HERE / "config" / "blog_shots.json").read_text())
    for name in blog.get("blog_only_rows", []):
        first = next(s["src"] for s in blog["shots"] if s["game"] == name)
        entries[f"blog:{name}"] = {"family": "Blog", "platform": "", "name": name, "days": [], "minutes": None,
                                   "earned": None, "total": None, "art": "https://fakeronjan.com" + first, "blog_only": True}

    # Games with no platform data that only show up in Ronjan's camera photos (config/camera_shots.json)
    camera = json.loads((HERE / "config" / "camera_shots.json").read_text())
    for name in camera.get("camera_only_rows", []):
        if f"blog:{name}" in entries:
            continue
        shots = sorted(s["time"] for s in camera["shots"] if s["game"] == name)
        entries[f"camera:{name}"] = {"family": "Photos", "platform": "", "name": name, "days": [], "minutes": None,
                                     "earned": None, "total": None, "blog_only": True,
                                     "art": "https://fakeronjan.github.io/gameplay-screenshots/t/cam-"
                                            + next(s["uuid"] for s in camera["shots"] if s["game"] == name)[:13].lower() + ".webp"}

    split_collections(entries, unlocks, cfg.get("collections", {}))
    # Play records Sony also counts another game's play time under, with no link to its trophy list
    # (config "play_record_lists": Rayman Origins: Enhanced Edition, bundled with Rayman Legends Retold on PS5,
    # has its time on Retold's record)
    extra = cfg.get("play_record_lists", {})
    stale = sorted(set(extra) - {f"psn-played:{tid}" for tid in psn["played"]}
                   | {c for v in extra.values() for c in v["lists"] if c not in entries})
    if stale:
        raise SystemExit(f"config/game_merges.json play_record_lists names entries that don't exist: {stale}")
    day_logs = logged_by_day() if extra else {}
    for tid, p in psn["played"].items():
        eid = f"psn-played:{tid}"
        if eid in extra:
            p = {**p, "trophy_lists": sorted(set(p.get("trophy_lists", []))
                                             | {c.removeprefix("psn:") for c in extra[eid]["lists"]})}
        add_play_record(entries, links, eid, p, day_logs.get(eid) if eid in extra else None)
    # Days seen on the phone while it was the controller for a console game (Jackbox): they go on
    # that console's copy (config/ios_games.json controller_days)
    ios_cfg = json.loads((HERE / "config" / "ios_games.json").read_text())
    for eid, days in ios_cfg.get("controller_days", {}).items():
        if eid not in entries:
            raise SystemExit(f"config/ios_games.json controller_days names {eid}, which doesn't exist")
        entries[eid]["days"] = sorted(set(entries[eid]["days"]) | {d["date"] for d in days})
    for u in unlocks:
        u.pop("group", None)
    return entries, unlocks, links


def split_collections(entries, unlocks, rules):
    """Split a collection's single trophy or achievement list into one entry per game it holds,
    so each game's unlocks join that game's row. Rules, in config/game_merges.json "collections":
      {"by": "prefix", "parts": {"ME1": "Mass Effect", ...}}  description starts "ME1: ..."
      {"by": "group",  "parts": {"default": "Uncharted 4: ...", "001": "..."}}  PSN trophy group
      {"by": "all",    "parts": {"*": "Mass Effect"}}  the whole list is one game
    The list's own hours (Xbox) are split by days with unlocks in each part, as an estimate."""
    missing = sorted(set(rules) - set(entries))
    if missing:
        raise SystemExit(f"config/game_merges.json collections name entries that don't exist: {missing}")
    for eid, rule in rules.items():
        parent = entries.pop(eid)
        parts = {}
        for u in unlocks:
            if u["entry"] != eid:
                continue
            if rule["by"] == "prefix":
                m = re.match(r"\s*([A-Za-z]+\d+)\b", u["detail"] or "")
                key_ = m.group(1) if m else None
            elif rule["by"] == "group":
                key_ = u.get("group") or "default"
            else:
                key_ = "*"
            if key_ not in rule["parts"]:
                raise SystemExit(f"{eid}: unlock {u['name']!r} matches no part of its collection rule")
            sub = f"{eid}#{key_}"
            part = parts.setdefault(sub, {**parent, "name": rule["parts"][key_], "days": [], "earned": 0,
                                          "total": None, "minutes": None})
            part["earned"] += 1
            if u["earned"]:
                part["days"].append(et_day(u["earned"]))
            u["entry"] = sub
        if rule["by"] == "all":  # the whole list is one game, so its trophy total is that game's
            for part in parts.values():
                part["total"] = parent.get("total")
        allocate(parent.get("minutes"), parent.get("sessions"), list(parts.values()), lambda e: len(set(e["days"])),
                 parent["name"])
        entries.update(parts)
        entries[eid] = {"split_into": sorted(parts)}  # placeholder so play records can find the parts


def allocate(minutes, sessions, parts, weight, source):
    """Share a collection's hours and sessions across its games by weight (days played).
    One game with any weight gets everything, and that's exact; several get an estimate."""
    weights = [weight(e) for e in parts]
    total = sum(weights)
    if not total:
        return False
    estimated = sum(1 for w in weights if w) > 1
    for e, w in zip(parts, weights):
        if not w:
            continue
        if minutes:
            e["minutes"] = (e.get("minutes") or 0) + round(minutes * w / total)
        if sessions:
            e["sessions"] = (e.get("sessions") or 0) + round(sessions * w / total)
        if estimated:
            e["estimated"] = True
            e.setdefault("estimated_from", []).append(display(source))
    return True


def add_play_record(entries, links, eid, p, day_log=None):
    """A PS4/PS5 play record (hours, sessions, first and last played) and Sony's link to its
    trophy lists. One game behind it: link it to that game. A collection of several games
    (Uncharted: The Nathan Drake Collection): share its hours across them by the days with
    trophies in each, counting only days inside the record's own first-to-last window, so a
    collection that Sony renamed an older purchase to doesn't pull in other games' years."""
    record = {"family": "PlayStation", "platform": "PS5" if p["category"] == "ps5_native_game" else "PS4",
              "name": p["name"], "days": [et_day(p[k]) for k in ("first_played", "last_played") if p.get(k)],
              "minutes": p["minutes"], "sessions": p.get("play_count"), "earned": None, "total": None,
              "art": p.get("image")}
    parts = []
    for cid in p.get("trophy_lists", []):
        e = entries.get(f"psn:{cid}")
        if e is None:
            continue
        parts += [s for s in e["split_into"]] if "split_into" in e else [f"psn:{cid}"]
    games = {word_key(entries[c]["name"]) for c in parts}
    if len(games) <= 1:
        entries[eid] = record
        links += [(eid, c) for c in parts]
        return
    first, last = (min(record["days"]), max(record["days"])) if record["days"] else (None, None)
    in_window = lambda e: len({d for d in e["days"] if first and first <= d <= last})
    comps = [entries[c] for c in parts]
    # Every minute logged by day (config "play_record_lists"): each day's minutes go to the games
    # with unlocks that day, evenly; a day with none goes to the record's own game (Ronjan 2026-12-12)
    if day_log and round(sum(day_log.values())) == record["minutes"]:
        own = [e for e in comps if word_key(e["name"]) == word_key(record["name"])] or comps
        for d, m in day_log.items():
            who = [e for e in comps if d in e["days"]] or own
            for e in who:
                e["minutes"] = (e.get("minutes") or 0) + m / len(who)
        for e in comps:
            if e.get("minutes"):
                e["minutes"] = round(e["minutes"])
        allocate(None, record["sessions"], comps, lambda e: e.get("minutes") or 0, record["name"])
        for e in comps:
            if e.get("minutes"):
                e["estimated"] = True
                e.setdefault("estimated_from", []).append(display(record["name"]))
        return
    for weight in (in_window, lambda e: len(set(e["days"]))):
        if allocate(record["minutes"], record["sessions"], comps, weight, record["name"]):
            sole = [e for e in comps if weight(e)]
            if len(sole) == 1:  # all of it is one game's, so its first and last played dates are too
                sole[0]["days"] = sole[0]["days"] + record["days"]
            return
    entries[eid] = record  # no trophies anywhere to go by: keep the record as its own row


def days_by_platform(es):
    groups = defaultdict(list)
    for e in es:
        groups[f'{e["family"]}|{e["platform"]}|{e.get("gamertag") or ""}'].append(e)
    out = {}
    for k, g in groups.items():
        dated = {d for e in g for d in e["days"]}
        # Nintendo's own count already includes its dated days (screenshot days, first, last)
        n = max(len(dated), sum(e.get("days_played") or 0 for e in g))
        if n:
            out[k] = n
    return out


def build():
    cfg = json.loads((HERE / "config" / "game_merges.json").read_text())
    entries, unlocks, links = entries_and_unlocks(cfg)
    entries = {k: v for k, v in entries.items() if "split_into" not in v}
    split = {e for group in cfg.get("split", []) for e in group}
    configured = {e for group in cfg.get("merge", []) + cfg.get("split", []) for e in group} | set(cfg.get("names", {})) \
        | set(cfg.get("family_play", [])) | set(cfg.get("timeline_always", []))
    unknown = sorted(configured - set(entries) - set(cfg.get("exclude", {})))
    if unknown:  # a stale id would silently stop a merge from applying
        raise SystemExit(f"config/game_merges.json names entries that don't exist: {unknown}")
    missing_excluded = sorted(set(cfg.get("exclude", {})) - set(entries))
    if missing_excluded:
        raise SystemExit(f"config/game_merges.json excludes entries that don't exist: {missing_excluded}")
    for eid in cfg.get("exclude", {}):  # apps, not games
        entries.pop(eid)

    g = Groups()
    for e in entries:
        g.find(e)
    for a, b in links:
        if a in entries and b in entries:
            g.union(a, b)
    by_key = defaultdict(list)
    for eid, e in entries.items():
        if eid not in split:
            by_key[key(e["name"])].append(eid)
    for ids in by_key.values():
        for other in ids[1:]:
            g.union(ids[0], other)
    for group in cfg.get("merge", []):
        for other in group[1:]:
            g.union(group[0], other)

    rows = defaultdict(list)
    for eid in entries:
        rows[g.find(eid)].append(eid)
    # PSN labels a cross-buy trophy list with every console it covers ("PS3,PS4"). When the game
    # has a play record on exactly one of those consoles and every trophy falls inside that record's
    # first-to-last played, the list goes on that console's line, so one copy isn't shown as two
    # (Ronjan 2026-12-12: Persona 5's PS4 and "PS3, PS4" lines). Trophies outside it were earned on
    # another console (Okami HD's 2012 PS3 trophies, years before its PS4 record)
    for ids in rows.values():
        records = defaultdict(list)
        for i in ids:
            if i.startswith("psn-played:") and entries[i]["days"]:
                records[entries[i]["platform"]].append((min(entries[i]["days"]), max(entries[i]["days"])))
        for i in ids:
            plats = entries[i]["platform"].split(",")
            if not i.startswith("psn:") or len(plats) < 2 or not entries[i]["days"]:
                continue
            match = set(records) & set(plats)
            if len(match) != 1:
                continue
            plat = match.pop()
            lo, hi = min(entries[i]["days"]), max(entries[i]["days"])
            if any(first <= lo and hi <= last for first, last in records[plat]):
                entries[i]["platform"] = plat
    # The release played, when it's an upgrade or one part of an "A + B" game (config/release_titles.json)
    titles = json.loads((HERE / "config" / "release_titles.json").read_text())["titles"]
    unknown = sorted(set(titles) - set(entries))
    if unknown:
        raise SystemExit(f"config/release_titles.json names entries that don't exist: {unknown}")
    for i, t in titles.items():
        entries[i]["release"] = t
    # A game no platform recorded hours for gets an estimate from its days with unlocks
    unlock_days = defaultdict(set)
    for u in unlocks:
        if u["earned"]:
            unlock_days[u["entry"]].add(et_day(u["earned"]))
    # Per console: a copy with unlocks but no hours gets an estimate, unless another copy on the
    # same console has recorded hours (a PS4 trophy list beside its PS4 play record). So the
    # 2011 PS3 Uncharted 3 gets hours even though its PS4 remaster has some.
    def consoles(e):
        return {p.strip() for p in e["platform"].replace("/", ",").split(",")} | {e["family"] + ":" + (e.get("gamertag") or "")}
    for ids in rows.values():
        covered = set()
        for i in ids:
            if entries[i]["minutes"]:
                covered |= {c for c in consoles(entries[i]) if ":" not in c}
        todo = [i for i in ids if not entries[i]["minutes"] and unlock_days.get(i) and not (consoles(entries[i]) & covered)]
        if not todo:
            continue
        days = set().union(*(unlock_days[i] for i in todo))
        name = display_name([{**entries[i], "id": i} for i in ids])
        total = hours_from_unlock_days(name, len(days)) * 60
        for i in todo:  # the estimate, shared by each copy's days
            entries[i]["minutes"] = round(total * len(unlock_days[i]) / sum(len(unlock_days[j]) for j in todo))
            entries[i]["estimated"] = True

    # PlayStation, Steam, and Xbox: the play model spreads a copy's hours over its first-to-last
    # played, with the row's trophy or achievement days on that platform counting as real play days.
    # Play records (PS4, PS5, Steam, Xbox One) have real hours and real first and last played; copies
    # with estimated hours (PS3, Vita, 360, collection shares) span first to last trophy or
    # achievement (Ronjan, 2026-11-12).
    ncfg = json.loads((HERE / "config" / "nintendo_overrides.json").read_text())
    # Since the daily refresh began (2026-10-28), playtime_log.json has each day's real minutes per
    # PlayStation and Steam play record: those count as is, on their days, and the model only
    # spreads the minutes from before the log (Ronjan 2026-11-18: 2 logged Balatro minutes had
    # moved "last played" to today and the model put ~8 h in the two weeks before it)
    log_start = "2026-10-28"
    logged = logged_by_day()
    shares_cfg = cfg.get("hours_month_shares", {})
    baseline = json.loads((HERE / "config" / "log_baseline.json").read_text())["last_played"]
    for ids in rows.values():
        fam_days = defaultdict(set)
        for i in ids:
            fam_days[entries[i]["family"]] |= unlock_days.get(i, set())
        for i in ids:
            e = entries[i]
            if e["family"] == "Nintendo" or not e["minutes"] or len(set(e["days"])) < 2:
                continue
            first, last = min(e["days"]), max(e["days"])
            day_log = logged.get(i, {})
            model_minutes = e["minutes"] - sum(day_log.values())
            # The model's span ends at the last day played before the log; logged days are exact
            pre = [d for d in e["days"] if d < log_start or d not in day_log]
            # Last played as of the day before the log began (config/log_baseline.json)
            base = baseline.get(i)
            if base and base < log_start:
                pre = sorted(set(pre) | {base})
            model_last = max(pre) if pre else first
            real = sorted(d for d in fam_days[e["family"]] | set(pre) if first <= d <= model_last)
            mh = {}
            if model_minutes > 0:
                if first < model_last:
                    mh = hours_span(first, model_last, model_minutes, ncfg["model"], real, ncfg["evidence"],
                                    cfg.get("hours_anchors", {}).get(i))
                else:
                    mh = {first[:7]: round(model_minutes, 1)}
            # Known monthly shares for a year (Steam's year-in-review): that year's minutes, reshaped
            for year, sh in {k: v for k, v in shares_cfg.get(i, {}).items() if k.isdigit()}.items():
                tot = sum(v for m, v in mh.items() if m[:4] == year)
                if tot:
                    mh = {m: v for m, v in mh.items() if m[:4] != year}
                    for m, w in sh.items():
                        mh[m] = round(mh.get(m, 0) + tot * w / sum(sh.values()), 1)
            for d, m in day_log.items():
                mh[d[:7]] = round(mh.get(d[:7], 0) + m, 1)
            e["modeled_hours"] = dict(sorted(mh.items()))
            e["span"] = [first, last]

    games = []
    for ids in rows.values():
        # Miiverse doesn't say which console a post was about: take it from Nintendo's own records
        # in the same row (the 3DS or Wii U one whose first-to-last played holds the post)
        records = [entries[i] for i in ids if i.startswith("nintendo:") and entries[i]["platform"] in ("3DS", "Wii U")]
        for i in ids:
            if not i.startswith("miiverse:") or not records:
                continue
            plats = {r["platform"] for r in records}
            if len(plats) > 1:
                d = min(entries[i]["days"])
                holds = {r["platform"] for r in records if r["days"] and min(r["days"]) <= d <= max(r["days"])}
                plats = holds if len(holds) == 1 else plats
            entries[i]["platform"] = "/".join(sorted(plats, key=["Wii U", "3DS"].index))
        es = [entries[i] for i in ids]
        days = sorted({d for e in es for d in e["days"]})
        if not days and not any(e["earned"] or e["minutes"] or e.get("blog_only") for e in es):
            continue  # owned or launched, with no unlocks, play time, or dated activity
        name = next((cfg["names"][i] for i in ids if i in cfg.get("names", {})), None) \
            or display_name([{**entries[i], "id": i} for i in ids])
        game_id = re.sub(r"[^a-z0-9]+", "-", key(name)).strip("-") or min(ids)
        mins = [e["minutes"] for e in es if e["minutes"]]
        rank = {"switch": 0, "nintendo": 0.5, "psn": 1, "xbox": 2, "psn-played": 3, "miiverse": 4, "steam": 5, "ios": 6, "gc": 6.2, "meta": 6.5, "blog": 7, "camera": 8, "ra": 9}
        arts = sorted((rank[i.split(":")[0]], entries[i]["art"]) for i in ids if entries[i].get("art"))
        games.append({
            "id": game_id, "name": name, "art": arts[0][1] if arts else None,
            "first": days[0] if days else None, "last": days[-1] if days else None, "days": days,
            # Only entries with activity count as platforms played: owning DOOM (2016) on Steam
            # without playing it doesn't make Steam a platform for DOOM
            "families": sorted({e["family"] for e in es if e["days"] or e["earned"] or e["minutes"]}),
            "days_by_family": {f: sorted({d for e in es if e["family"] == f for d in e["days"]})
                               for f in sorted({e["family"] for e in es if e["days"]})},
            # Days played per platform, keyed like the page's Platforms table (family|platform|gamertag):
            # dated days, plus a Nintendo record's days beyond the ones it has dates for
            "days_by_platform": days_by_platform(es),
            # Nintendo records count days played without dates: the row's days are its dated days
            # plus the Nintendo days beyond the ones it has dates for (a close estimate)
            "days_played": len(days) + max(0, sum(e.get("days_played") or 0 for e in es)
                                           - len({d for e in es if e["family"] == "Nintendo" for d in e["days"]})),
            # First-to-last played on a Nintendo record, for the timeline's span bar
            # [first, last, platform family] per modeled record, for the Timeline's bands
            "spans": sorted(e["span"] + [e["family"]] for e in es if e.get("span")),
            "family_play": any(e.get("family_play") for e in es) or bool(set(ids) & set(cfg.get("family_play", []))),
            # Shown on the Timeline even with family play hidden (config "timeline_always")
            "timeline_always": bool(set(ids) & set(cfg.get("timeline_always", []))),
            "hours": round(sum(mins) / 60, 1) if mins else None,
            "hours_estimated": any(e.get("estimated") for e in es),
            "estimated_from": sorted({s for e in es for s in e.get("estimated_from", [])}),
            "sessions": sum(e.get("sessions") or 0 for e in es) or None,
            "entries": sorted(({"id": i, **{k: v for k, v in entries[i].items() if k != "days"},
                                "name": display(entries[i]["name"]),
                                "first": min(entries[i]["days"], default=None),
                                "last": max(entries[i]["days"], default=None)} for i in ids),
                              key=lambda x: (x["first"] or "9", x["id"])),
        })
    # Unique ids (two different games can share a key-derived slug only through a split)
    seen = defaultdict(int)
    for row in sorted(games, key=lambda r: r["first"] or ""):
        seen[row["id"]] += 1
        if seen[row["id"]] > 1:
            row["id"] += f"-{seen[row['id']]}"
    games.sort(key=lambda r: (r["last"] or "", r["name"]), reverse=True)

    # Other versions of a game kept as their own rows (remakes): each row lists the others
    entry_row = {e["id"]: row for row in games for e in row["entries"]}
    for group in cfg.get("versions", []):
        missing = [i for i in group if i not in entry_row]
        if missing:
            raise SystemExit(f"config/game_merges.json versions name entries that aren't on the page: {missing}")
        vrows = [entry_row[i] for i in group]
        for r in vrows:
            r["versions"] = [{"id": o["id"], "name": o["name"]} for o in vrows if o is not r]

    shown = {e["id"] for row in games for e in row["entries"]}
    lost = sorted(set(cfg.get("names", {})) - shown)
    if lost:  # a rename keyed to an entry that isn't in any row would silently do nothing
        raise SystemExit(f"config/game_merges.json renames entries that aren't on the page: {lost}")
    entry_game = {e["id"]: row["id"] for row in games for e in row["entries"]}
    for u in unlocks:
        u["game"] = entry_game.get(u["entry"])
        u["name"] = clean(u["name"] or "")
    unlocks = [u for u in unlocks if u["game"]]
    # Each trophy list's running count of unlocks at the end of every year it had one (dated
    # unlocks only); the Timeline ranks a year's "Most completed" by that count over the total
    by_year = defaultdict(lambda: defaultdict(int))
    for u in unlocks:
        if u["earned"]:
            by_year[u["entry"]][u["earned"][:4]] += 1
        elif u.get("earned_year"):  # undated, but the whole list falls inside one year (ios_achievements.json)
            by_year[u["entry"]][u["earned_year"]] += 1
    # A trophy list whose platinum is earned, with its date (PlayStation; Platinum pills on the
    # Games tab, and on the Timeline from that year on)
    platinum = {u["entry"]: u["earned"][:10] for u in unlocks if u["earned"] and u.get("kind") == "platinum"}
    for row in games:
        for e in row["entries"]:
            if e["id"] in platinum:
                e["platinum"] = platinum[e["id"]]  # the day it was earned
            if e.get("total") and by_year.get(e["id"]):
                run, e["earned_by_year"] = 0, {}
                for y in sorted(by_year[e["id"]]):
                    run += by_year[e["id"]][y]
                    e["earned_by_year"][y] = run
    unlocks.sort(key=lambda u: (u["earned"] or "", u["game"], u["name"]), reverse=True)

    # Old game page ids (a merge or rename changed them): the page redirects them to the row
    ids_now = {r["id"]: r for r in games}
    for old, new in cfg.get("old_ids", {}).items():
        if new not in ids_now:
            raise SystemExit(f"config/game_merges.json old_ids points {old} at {new}, which isn't a row")
        ids_now[new].setdefault("old_ids", []).append(old)

    # Original North American release dates (config/release_dates.json, 2026-11-18 import)
    released = json.loads((HERE / "config" / "release_dates.json").read_text())["dates"]
    for r in games:
        if released.get(r["id"], {}).get("date"):
            r["released"] = released[r["id"]]["date"]

    # Series (config/series.json, curated by Ronjan): each row lists its series' ids, and
    # series.json lists each series' games, for the Series tab and series pages
    series_cfg = json.loads((HERE / "config" / "series.json").read_text())["series"]
    by_name = {r["name"]: r for r in games}
    series = []
    for sname, members in series_cfg.items():
        missing = [m for m in members if m not in by_name]
        if missing:
            raise SystemExit(f"config/series.json {sname!r} names games that aren't rows: {missing}")
        sid = re.sub(r"[^a-z0-9]+", "-", key(sname)).strip("-")
        series.append({"id": sid, "name": sname, "games": [by_name[m]["id"] for m in members]})
        for m in members:
            by_name[m].setdefault("series", []).append(sid)
    (DATA / "series.json").write_text(json.dumps(series, indent=1, ensure_ascii=False) + "\n")
    ra_unmatched(games, cfg)
    (DATA / "games.json").write_text(json.dumps(games, indent=1, ensure_ascii=False) + "\n")
    (DATA / "unlocks.json").write_text(json.dumps(unlocks, indent=1, ensure_ascii=False) + "\n")
    multi = sum(1 for r in games if len(r["families"]) > 1)
    print(f"games: {len(games)} rows from {len(entries)} entries ({multi} on more than one platform family); "
          f"{len(unlocks)} unlocks")


STOP = {"the", "a", "an", "of", "and", "to", "in", "on", "for", "game", "video"}


def ra_unmatched(games, cfg):
    """RetroAchievements games that joined no other platform's game (Ronjan 2026-12-27): a running
    list of question marks, each with the closest names already on the page. A game leaves the list
    once it's merged (config merge) or confirmed a new game (config ra_new). The monthly checklist
    email shows the list."""
    confirmed = set(cfg.get("ra_new", {}))
    on_page = {e["id"] for r in games for e in r["entries"]}
    stale = sorted(confirmed - on_page)
    if stale:
        raise SystemExit(f"config/game_merges.json ra_new names entries that aren't on the page: {stale}")
    others = [r for r in games if not all(e["id"].startswith("ra:") for e in r["entries"])]
    out = []
    for r in games:
        ids = [e["id"] for e in r["entries"]]
        if not all(i.startswith("ra:") for i in ids) or set(ids) & confirmed:
            continue
        k = key(r["name"])
        words = set(k.split()) - STOP
        scored = []
        for o in others:
            ok = key(o["name"])
            owords = set(ok.split()) - STOP
            # share of this game's words found in the other name ("Batman" in "Batman: Arkham Asylum")
            overlap = len(words & owords) / len(words) if words else 0
            ratio = SequenceMatcher(None, k, ok).ratio()
            score = max(ratio, overlap)
            if score >= 0.6:  # ties go to the closer spelling: "Tetris (Game Boy)" before "Puyo Puyo Tetris"
                scored.append((round(score, 2), round(ratio, 2), o["name"], o["id"]))
        scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
        out.append({"entries": ids, "name": r["name"],
                    "console": next((e.get("console") for e in r["entries"] if e.get("console")), None),
                    "first": r["first"],
                    "closest": [{"name": n, "id": i, "score": sc} for sc, _, n, i in scored[:3]]})
    (DATA / "ra_unmatched.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"retroachievements: {len(out)} game(s) matched nothing on the page and aren't confirmed new")


if __name__ == "__main__":
    build()

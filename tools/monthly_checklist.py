"""Monthly checklist email for the video game site (Ronjan, 2026-12-06).

Runs on the 1st (launchd com.ronjan.gameplay.monthly-checklist, hourly 9:00-20:00 until sent).
Pulls the repo, then checks:
  - Switch and PlayStation screenshots: newest copy in the archives vs play since then
  - PSN and Nintendo token expiry (repo variables)
  - games new since last month's email: series candidates, possible other versions,
    missing art or release date, names worth a look
  - RetroAchievements games that matched nothing on the page (running list until resolved)
  - the daily update's runs over the past month
and emails Ronjan a checklist. Gmail app password is finance-monitor's Keychain entry.

    .venv/bin/python tools/monthly_checklist.py            send if this month's isn't sent yet
    .venv/bin/python tools/monthly_checklist.py --preview  print the checklist, send nothing, save nothing
    .venv/bin/python tools/monthly_checklist.py --force    send even if already sent this month

State (which games existed at the last email) is local/checklist_state.json."""
import argparse
import html
import json
import re
import smtplib
import ssl
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "local" / "checklist_state.json"
LOG = ROOT / "local" / "checklist.log"
SWITCH = Path.home() / "Documents/Archive/Nintendo/Nintendo Switch Screenshots"
SONY = Path.home() / "Documents/Archive/Sony PlayStation Screenshots"
ME = "rjsikdar@gmail.com"
SITE = "https://fakeronjan.com/video-games/gameplay-stats/"


def log(msg):
    LOG.parent.mkdir(exist_ok=True)
    with open(LOG, "a") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M} {msg}\n")


def sh(*cmd):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True).stdout


def fmt(d):
    return f"{d.month}/{d.day}/{d.year}"


def key(n):
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"\(.*?\)", "", n.lower())).split()


# ---- screenshots -------------------------------------------------------------------------
def newest_switch():
    best = None
    for p in SWITCH.rglob("*"):
        m = re.match(r"(\d{8})\d{6}", p.name)
        if m and (best is None or m.group(1) > best):
            best = m.group(1)
    return datetime.strptime(best, "%Y%m%d").date() if best else None


def newest_sony():
    best = None
    for p in SONY.rglob("*"):
        m = re.search(r"_(\d{8})\d{6}\.\w+$", p.name)
        if m and (best is None or m.group(1) > best):
            best = m.group(1)
    return datetime.strptime(best, "%Y%m%d").date() if best else None


def played_since(games, family, since):
    """{game name: days played after `since`} for one platform family, Ronjan's own play only."""
    out = {}
    for g in games:
        if g.get("family_play"):
            continue
        n = sum(1 for d in g.get("days_by_family", {}).get(family, []) if d > since.isoformat())
        if n:
            out[g["name"]] = n
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def screenshot_item(label, newest, games, family):
    if not newest:
        return ("todo", f"{label} screenshots", "couldn't find the archive folder")
    since = played_since(games, family, newest)
    if not since:
        return ("ok", f"{label} screenshots", f"newest copy is from {fmt(newest)}, no play since")
    days = len({d for g in games if not g.get("family_play")
                for d in g.get("days_by_family", {}).get(family, []) if d > newest.isoformat()})
    top = ", ".join(f"{n} ({c})" for n, c in list(since.items())[:6])
    return ("todo", f"{label} screenshots",
            f"newest copy is from {fmt(newest)}; {days} days played since: {top}. "
            "Copy them over, then ask Claude to run the screenshot sync")


# ---- tokens ------------------------------------------------------------------------------
def token_items(today):
    out = []
    vars_ = {v["name"]: v["value"] for v in json.loads(sh("gh", "variable", "list", "--json", "name,value"))}
    for var, label, how in [("PSN_NPSSO_EXPIRES", "PlayStation sign-in token",
                             "renew with `! bash ~/npsso.sh`"),
                            ("NINTENDO_TOKEN_EXPIRES", "Nintendo sign-in token", "ask Claude to renew it")]:
        if var not in vars_:
            continue
        exp = date.fromisoformat(vars_[var])
        left = (exp - today).days
        if left <= 45:
            out.append(("todo", label, f"expires {fmt(exp)} ({left} days); {how}"))
        else:
            out.append(("ok", label, f"good until {fmt(exp)}"))
    return out


# ---- new games ---------------------------------------------------------------------------
def new_game_items(games, known, series_cfg, release):
    members = {n: s for s, ns in series_cfg.items() for n in ns}
    new = [g for g in games if g["id"] not in known]
    if not new:
        return [("ok", "New games", "none since last month")], []
    out = [("info", "New games", f"{len(new)}: " + ", ".join(g["name"] for g in new))]

    series_hits, version_hits = [], []
    for g in new:
        k = key(g["name"])
        if g["name"] not in members:
            hits = sorted({s for s, ns in series_cfg.items()
                           if " ".join(key(s)) in " ".join(k) or any(key(m)[:2] == k[:2] for m in ns)})
            if hits:
                series_hits.append(f"{g['name']} → {' / '.join(hits)}")
        linked = {v["id"] for v in g.get("versions", [])}
        for o in games:
            if o["id"] == g["id"] or o["id"] in linked:
                continue
            ok = key(o["name"])
            short, long_ = sorted([k, ok], key=len)
            extra = long_[len(short):]
            # one name is the other plus words (Rayman Legends -> Rayman Legends Retold), but a
            # bare sequel number (Temple Run 2, GTA V -> VI) is a new game, not a version
            if len(short) >= 2 and long_[:len(short)] == short and extra \
                    and not (len(extra) == 1 and re.fullmatch(r"\d+|[ivx]+", extra[0])):
                if not (g["name"] in members and members.get(o["name"]) == members[g["name"]]):
                    version_hits.append(f"{g['name']} ↔ {o['name']}")
    out.append(("todo" if series_hits else "ok", "Series",
                "may belong in a series: " + "; ".join(series_hits) if series_hits else "no new games look like series members"))
    out.append(("todo" if version_hits else "ok", "Other versions",
                "could be versions of the same game (link, merge, or neither): " + "; ".join(version_hits)
                if version_hits else "no new games look like versions of existing ones"))

    missing = []
    for g in new:
        gaps = [w for w, bad in [("art", not g.get("art") and not g.get("img")),
                                 ("release date", g["id"] not in release)] if bad]
        if gaps:
            missing.append(f"{g['name']} ({' and '.join(gaps)})")
    out.append(("todo" if missing else "ok", "Art and release dates",
                "missing: " + "; ".join(missing) if missing else "all new games have both"))

    odd = [g["name"] for g in new if re.search(
        r"\b(edition|remaster(ed)?|trophies|trophy|achievements|ps[345]|ps vita|xbox|switch|demo|trial)\b|[™®]",
        re.sub(r"\(.*?\)", "", g["name"]), re.I)]   # (Switch 2)-style suffixes are deliberate
    out.append(("todo" if odd else "ok", "Names",
                "worth a look (edition or platform words in the name): " + "; ".join(odd)
                if odd else "nothing unusual in the new names"))
    return out, [g["id"] for g in games]


def ra_item():
    """RetroAchievements games that matched nothing on the page (build_games.ra_unmatched). They stay
    on the list every month until merged or confirmed new in config/game_merges.json ra_new."""
    path = ROOT / "docs/data/ra_unmatched.json"
    flagged = json.loads(path.read_text()) if path.exists() else []
    if not flagged:
        return ("ok", "RetroAchievements matches", "every RetroAchievements game matches a game on the page or is confirmed new")
    parts = []
    for g in flagged:
        close = ", ".join(c["name"] for c in g["closest"])
        parts.append(f"{g['name']} ({g['console']}): " + (f"closest {close}" if close else "nothing close"))
    return ("todo", "RetroAchievements matches",
            "same game as one already on the page, or a new game? Ask Claude to merge or confirm: " + "; ".join(parts))


# ---- pipeline ----------------------------------------------------------------------------
def pipeline_item(today):
    since = (today - timedelta(days=31)).isoformat()
    runs = json.loads(sh("gh", "run", "list", "-w", "Update Gameplay Stats", "-L", "200", "--created", f">={since}",
                         "--json", "conclusion,createdAt"))
    bad = [r for r in runs if r["conclusion"] == "failure"]
    days = sorted({r["createdAt"][:10] for r in runs if r["conclusion"] == "success"})
    last = days[-1] if days else None
    if bad and last and last >= (today - timedelta(days=2)).isoformat() and runs[0]["conclusion"] == "success":
        return ("info", "Daily update", f"{len(bad)} failed run(s) of {len(runs)} in the past month, "
                                        f"working again since; last success {fmt(date.fromisoformat(last))}")
    if bad or not last or last < (today - timedelta(days=2)).isoformat():
        detail = f"{len(bad)} failed run(s) of {len(runs)} in the past month"
        detail += f"; last success {fmt(date.fromisoformat(last))}" if last else "; no successful run"
        return ("todo", "Daily update", detail + ". Ask Claude to look")
    return ("ok", "Daily update", f"{len(runs)} runs in the past month, all succeeded")


# ---- email -------------------------------------------------------------------------------
def render(items, month):
    todo = [i for i in items if i[0] == "todo"]
    rows = []
    for status, label, detail in items:
        mark = {"todo": "☐", "ok": "✓", "info": "•"}[status]
        color = {"todo": "#b3261e", "ok": "#2e7d32", "info": "#555"}[status]
        rows.append(f'<tr><td style="padding:8px 10px 8px 0;vertical-align:top;color:{color};font-size:18px">{mark}</td>'
                    f'<td style="padding:8px 0;vertical-align:top"><b>{html.escape(label)}</b><br>'
                    f'<span style="color:#444">{html.escape(detail)}</span></td></tr>')
    head = f"{len(todo)} thing{'s' if len(todo) != 1 else ''} to do" if todo else "Nothing needed this month"
    page = (f'<div style="font-family:Roboto,Helvetica,Arial,sans-serif;max-width:640px;font-size:15px;line-height:1.45">'
            f'<h2 style="margin:0 0 4px">Video game site checklist, {month}</h2>'
            f'<p style="margin:0 0 14px;color:#444">{head}. <a href="{SITE}">Gameplay Stats</a></p>'
            f'<table style="border-collapse:collapse">{"".join(rows)}</table></div>')
    text = "\n".join(f"[{'x' if s != 'todo' else ' '}] {l}: {d}" for s, l, d in items)
    return head, page, text


def send(subject, page, text):
    pw = subprocess.run(["security", "find-generic-password", "-s", "finance-monitor.gmail.app_password", "-w"],
                        capture_output=True, text=True, check=True).stdout.strip().replace(" ", "")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, f"Gameplay Stats <{ME}>", ME
    msg.set_content(text)
    msg.add_alternative(page, subtype="html")
    for attempt in range(3):
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=60) as s:
                s.login(ME, pw)
                s.send_message(msg)
            return
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, OSError):
            if attempt == 2:
                raise
            time.sleep(30 * (attempt + 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    today = date.today()
    month = f"{today:%B %Y}"
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    if not a.preview and not a.force and state.get("sent") == f"{today:%Y-%m}":
        print("already sent this month")
        return
    try:
        sh("git", "pull", "-q", "--ff-only")
    except subprocess.CalledProcessError as e:
        log(f"git pull failed, checking the local copy: {e.stderr.strip()}")
    games = json.loads((ROOT / "docs/data/games.json").read_text())
    series_cfg = json.loads((ROOT / "config/series.json").read_text())["series"]
    release = json.loads((ROOT / "config/release_dates.json").read_text())["dates"]

    items = [screenshot_item("Switch", newest_switch(), games, "Nintendo"),
             screenshot_item("PlayStation", newest_sony(), games, "PlayStation")]
    items += token_items(today)
    known = set(state.get("known_ids") or [g["id"] for g in games])
    new_items, ids = new_game_items(games, known, series_cfg, release)
    items += new_items
    items.append(ra_item())
    items.append(pipeline_item(today))

    head, page, text = render(items, month)
    if a.preview:
        print(text)
        return
    send(f"Video game site checklist, {month}: {head.lower()}", page, text)
    state.update(sent=f"{today:%Y-%m}", known_ids=ids or [g["id"] for g in games], sent_at=datetime.now().isoformat())
    STATE.write_text(json.dumps(state, indent=1))
    log(f"sent {month}: {head}")
    print("sent:", head)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        log(f"FAILED: {e!r}")
        raise

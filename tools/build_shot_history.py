#!/usr/bin/env python3
"""Past FLB seasons' shot charts for the Agent Hub (one file per season, static).

python build_shot_history.py HIST_DIR history.json player_aliases.json OUT_DIR
HIST_DIR has json/<id>.json (Genius data.json) and pages/<id>.html (page with the competition id).
Writes OUT_DIR/<season>.json = {"season": "2024-25", "games": n, "p": {player id: [x, y, f, x, y, f, ...]}}
x, y = court position x 10 (Genius 0-100 frame, mirrored to one basket), f = made | three << 1 | quarter << 2 | assisted << 5.
Player ids and alias groups follow build_history.py, so they match history.json.
"""
import json, sys, os, re, glob, unicodedata, collections

hist, hist_f, alias_f, out_dir = sys.argv[1:5]
SEASON = {"16408": "2016-17", "19608": "2017-18", "21934": "2018-19", "26000": "2019-20", "29597": "2020-21", "31149": "2021-22",
          "34502": "2022-23", "36307": "2023-24", "39158": "2024-25", "42001": "2025-26"}

def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.strip())

def pid_of(first, fam):
    return re.sub(r"[^a-z0-9]+", "-", f"{norm(first)} {norm(fam)}".lower()).strip("-")

H = json.load(open(hist_f))["players"]
aliases = json.load(open(alias_f)) if os.path.exists(alias_f) else {}
group = {}
for a, b in aliases.items():
    pa, pb = pid_of(*a.split(" ", 1)), pid_of(*b.split(" ", 1))
    g = group.get(pa) or group.get(pb) or set()
    g |= {pa, pb}
    for x in g:
        group[x] = g

def zone(x, y, is3):  # same as the app's zone()
    a, c = x * .28, y * .15
    if is3: return "C3" if a < 2.99 else "AB3"
    if ((a - 1.575) ** 2 + (c - 7.5) ** 2) ** .5 < 1.25: return "RA"
    if a < 5.8 and abs(c - 7.5) < 2.45: return "PT"
    return "MR"

shots = collections.defaultdict(lambda: collections.defaultdict(list))  # season -> raw pid -> flat list
zones = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))  # season -> zone -> [made, att] (league)
games = collections.Counter()
for f in sorted(glob.glob(os.path.join(hist, "json", "*.json"))):
    gid = os.path.basename(f)[:-5]
    page = os.path.join(hist, "pages", gid + ".html")
    if not os.path.exists(page):
        continue
    m = re.search(r"page_comp_id_(\d+)", open(page, errors="ignore").read())
    season = SEASON.get(m[1]) if m else None
    if not season:
        continue
    try:
        d = json.load(open(f))
    except Exception:
        continue
    if not d.get("tm"):
        continue
    games[season] += 1
    assisted = {e.get("previousAction") for e in d.get("pbp") or [] if e.get("actionType") == "assist" and e.get("previousAction")}
    for k in ("1", "2"):
        t = d["tm"][k]
        pl = t.get("pl") or {}
        for s in t.get("shot") or []:
            p = pl.get(str(s.get("pno")))
            if not p or s.get("x") is None:
                continue
            x, y = float(s["x"]), float(s["y"])
            if x > 50:
                x, y = 100 - x, 100 - y
            made = 1 if s.get("r") else 0
            three = 1 if s.get("actionType") == "3pt" else 0
            q = min(int(s.get("per") or 1), 7)
            ast = 1 if made and s.get("actionNumber") in assisted else 0
            z = zones[season][zone(x, y, three)]; z[0] += made; z[1] += 1
            shots[season][pid_of(p.get("firstName"), p.get("familyName"))] += [round(x * 10), round(y * 10), made | three << 1 | q << 2 | ast << 5]

os.makedirs(out_dir, exist_ok=True)
total = 0
for season in SEASON.values():
    if season not in shots:
        continue
    out = {}
    for pid in H:
        flat = []
        for c in sorted(group.get(pid, {pid})):
            flat += shots[season].get(c, [])
        if flat:
            out[pid] = flat
    total += sum(len(v) // 3 for v in out.values())
    json.dump(dict(season=season, games=games[season], z=zones[season], p=out), open(os.path.join(out_dir, f"{season}.json"), "w"), separators=(",", ":"))
    print(season, "games", games[season], "players", len(out), "shots", sum(len(v) // 3 for v in out.values()),
          "bytes", os.path.getsize(os.path.join(out_dir, f"{season}.json")))
print("total shots", total)

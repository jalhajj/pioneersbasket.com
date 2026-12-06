#!/usr/bin/env python3
"""FLB Genius Sports game JSONs -> compact per-player dataset for the Agent Hub app.

python build_data.py raw_dir games.json status.json out.json
"""
import json, sys, os, re, collections

raw, games_f, status_f, out_f = sys.argv[1:5]
GAMES = json.load(open(games_f))
STATUS = json.load(open(status_f))

def norm(s):
    return re.sub(r"\s+", " ", (s or "").strip())

def status_of(first, family):
    first, family = norm(first), norm(family)
    for k in (f"{first} {family}", f"{first.split(' ')[0]} {family}" if first else "", family):
        if k and k in STATUS:
            return STATUS[k]
    return "?"

def clock_sec(c):
    p = c.split(":")
    return int(p[0]) * 60 + int(p[1]) + (int(p[2]) / 100 if len(p) > 2 else 0)

def elapsed(per, clock):
    if per <= 4:
        return (per - 1) * 600 + 600 - clock_sec(clock)
    return 2400 + (per - 5) * 300 + 300 - clock_sec(clock)

def mins(s):
    if not s:
        return 0
    m, sec = s.split(":")
    return int(m) * 60 + int(sec)

SUB = {}  # shot subtype -> index
LU_IDX = {}  # lineup tuple -> index
def subidx(s):
    s = s or "other"
    if s not in SUB:
        SUB[s] = len(SUB)
    return SUB[s]

# ---------- one player, one name: merge spellings (same team + same shirt number + close name), aliases decide the display name
import difflib, unicodedata
def fold(x):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKD", x or "").encode("ascii", "ignore").decode().lower().strip())
# other leagues: league.json next to the status file ({"prefix": "gre:", "intl": true, "teams": {raw name: display name}})
_lf = os.path.join(os.path.dirname(os.path.abspath(status_f)), "league.json")
LEAGUE = json.load(open(_lf)) if os.path.exists(_lf) else {}
PFX = LEAGUE.get("prefix", "")
_TM = {k.lower(): v for k, v in LEAGUE.get("teams", {}).items()}
def _case(w):
    if w.upper().strip(".") in ("II", "III", "IV", "V"):
        return w.upper()
    if not (w.isupper() and len(w) > 1) or "." in w:
        return w
    return "-".join("'".join(y[:1].upper() + y[1:].lower() for y in x.split("'")) for x in w.split("-"))
def pname(p):
    """(first, family) as shown; other leagues use the Latin-script international name and fix ALL-CAPS names."""
    f, fam = norm(p.get("firstName")), norm(p.get("familyName"))
    if LEAGUE.get("intl"):
        if p.get("internationalFamilyName") and not (f + fam).isascii():
            f, fam = norm(p.get("internationalFirstName")), norm(p.get("internationalFamilyName"))
        fix = LEAGUE.get("names", {}).get(f"{f} {fam}")  # games where the Latin name is missing
        if fix:
            f, fam = (fix.split(" ", 1) + [""])[:2]
        f, fam = " ".join(_case(w) for w in f.split()), " ".join(_case(w) for w in fam.split())
    return f, fam
def tname(t):
    raw = norm(t.get("nameInternational") or t.get("name")) if LEAGUE else norm(t.get("name"))
    return _TM.get(raw.lower(), raw)
def rawpid(first, fam):
    n = f"{norm(first)} {norm(fam)}"
    if PFX:  # FLB ids stay exactly as before (agents' saved lists use them)
        n = unicodedata.normalize("NFKD", n).encode("ascii", "ignore").decode()
    return PFX + re.sub(r"[^a-z0-9]+", "-", n.lower()).strip("-")
ALIAS = {}
for fn in ("player_aliases.json", "name_fixes.json"):
    fp = os.path.join(os.path.dirname(os.path.abspath(status_f)), fn)
    if os.path.exists(fp):
        ALIAS.update(json.load(open(fp)))
alias_targets = {fold(v) for v in ALIAS.values()}
parent = {}
def find(x):
    while parent.setdefault(x, x) != x:
        parent[x] = parent[parent[x]]; x = parent[x]
    return x
def union(a, b):
    ra, rb = find(a), find(b)
    if ra != rb: parent[rb] = ra
seen_names, apps, slots = {}, collections.Counter(), collections.defaultdict(set)
for label, gid, date, yt, final in GAMES:
    dd = json.load(open(os.path.join(raw, f"{gid}.json")))
    for k in ("1", "2"):
        for p in dd["tm"][k]["pl"].values():
            first, fam = pname(p)
            rp = rawpid(first, fam); find(rp)
            seen_names[rp] = (first, fam)
            if mins(p.get("sMinutes")) > 0: apps[rp] += 1
            slots[(tname(dd["tm"][k]), str(p.get("shirtNumber", "")))].add(rp)
for a, b in ALIAS.items():
    pa, pb = rawpid(*(a.split(" ", 1) + [""])[:2]), rawpid(*(b.split(" ", 1) + [""])[:2])
    if pa in seen_names or pb in seen_names:
        union(pa, pb)
MERGES = []
for (team, no), rps in slots.items():
    rps = sorted(rps)
    for i, a in enumerate(rps):
        for b in rps[i + 1:]:
            na, nb = " ".join(seen_names[a]), " ".join(seen_names[b])
            fa, fb = fold(seen_names[a][1]), fold(seen_names[b][1])
            r = difflib.SequenceMatcher(None, fold(na), fold(nb)).ratio()
            if r >= 0.75 or (fa == fb and fold(seen_names[a][0])[:1] == fold(seen_names[b][0])[:1]):
                if find(a) != find(b): MERGES.append(f"{team} #{no}: {na} = {nb}")
                union(a, b)
groups = collections.defaultdict(list)
for rp in seen_names: groups[find(rp)].append(rp)
CANON = {}
for members in groups.values():
    pref = [m for m in members if fold(" ".join(seen_names[m])) in alias_targets]
    best = (pref or sorted(members, key=lambda m: (-apps[m], -len(" ".join(seen_names[m])))))[0]
    for m in members: CANON[m] = best
ALT = collections.defaultdict(list)
for m, c in CANON.items():
    if m != c: ALT[c].append(m)

players = {}   # pid -> info
lines = []
games_out = []
teams = set()

for label, gid, date, yt, final in GAMES:
    d = json.load(open(os.path.join(raw, f"{gid}.json")))
    T = d["tm"]
    names = {k: tname(T[k]) for k in ("1", "2")}
    score = {k: T[k]["score"] for k in ("1", "2")}
    if final:
        score = {"1": final[0], "2": final[1]}
    teams.update(names.values())
    gi = len(games_out)
    games_out.append(dict(id=gid, label=label, date=date, yt=yt, home=names["1"], away=names["2"],
                          hs=score["1"], as_=score["2"], truncated=bool(final)))

    # roster maps
    pid_of = {}
    for k in ("1", "2"):
        for pno, p in T[k]["pl"].items():
            first, fam = pname(p)
            pid = CANON.get(rawpid(first, fam), rawpid(first, fam))
            pid_of[(int(k), int(pno))] = pid
            cf, cfam = seen_names.get(pid, (first, fam))
            if pid not in players:
                st = status_of(cf, cfam)
                for alt in ALT.get(pid, []):
                    if st == "?": st = status_of(*seen_names[alt])
                players[pid] = dict(first=cf, family=cfam, teams=[], st=st, pos="", no="", alt=ALT.get(pid, []))
            info = players[pid]
            if names[k] not in info["teams"]:
                info["teams"].append(names[k])
            if p.get("playingPosition"):
                info["pos"] = p["playingPosition"]
            info["no"] = p.get("shirtNumber", "")

    # team totals
    tt = {}
    for k in ("1", "2"):
        t = T[k]
        tt[k] = dict(fga=t["tot_sFieldGoalsAttempted"], fta=t["tot_sFreeThrowsAttempted"], tov=t["tot_sTurnovers"],
                     oreb=t["tot_sReboundsOffensive"], dreb=t["tot_sReboundsDefensive"], fgm=t["tot_sFieldGoalsMade"],
                     pts=score[k], tpa=t["tot_sThreePointersAttempted"])

    pbp = sorted(d["pbp"], key=lambda e: e["actionNumber"])
    by_num = {e["actionNumber"]: e for e in pbp}
    shots_by_num = {}
    for k in ("1", "2"):
        for s in T[k].get("shot", []):
            shots_by_num[s["actionNumber"]] = s

    # ---- on/off tracking
    on = {1: set(), 2: set()}
    for k in ("1", "2"):
        for pno, p in T[k]["pl"].items():
            if p.get("starter") == 1:
                on[int(k)].add(int(pno))
    acc = collections.defaultdict(lambda: dict(sec=0.0, pf=0, pa=0, posf=0.0, posa=0.0, q=[[0.0, 0, 0] for _ in range(5)]))
    lacc = collections.defaultdict(lambda: [0.0, 0, 0, 0.0, 0.0])  # (side, lineup tuple) -> sec, pf, pa, posf, posa
    lkey = lambda side: (side, tuple(sorted(pid_of.get((side, x), "?") for x in on[side])))
    last_t = 0.0
    qpts = collections.defaultdict(lambda: [0, 0, 0, 0, 0])
    clutch = collections.defaultdict(lambda: collections.Counter())
    pots = collections.Counter()
    ast_to = collections.defaultdict(collections.Counter)    # assister -> scorer
    ast_shots = collections.defaultdict(list)                  # assister -> [x,y,is3]
    assisted_by = collections.defaultdict(collections.Counter) # scorer -> assister
    moments = collections.defaultdict(list)
    s1 = s2 = 0

    def poss_event(tno, w):
        for side in (1, 2):
            lacc[lkey(side)][3 if side == tno else 4] += w
        for side in (1, 2):
            for pno in on[side]:
                a = acc[(side, pno)]
                if side == tno:
                    a["posf"] += w
                else:
                    a["posa"] += w

    for e in pbp:
        at = e["actionType"]
        per = e.get("period", 1)
        if e.get("clock") and at not in ("game",):
            t = elapsed(per, e["clock"])
            if t > last_t:
                dt = t - last_t
                for side in (1, 2):
                    lacc[lkey(side)][0] += dt
                    for pno in on[side]:
                        acc[(side, pno)]["sec"] += dt
                        acc[(side, pno)]["q"][min(per, 5) - 1][0] += dt
                last_t = t
        tno, pno = e.get("tno", 0), e.get("pno", 0)
        margin_before = s1 - s2
        try:
            ns1, ns2 = int(e.get("s1") or s1), int(e.get("s2") or s2)
        except ValueError:
            ns1, ns2 = s1, s2

        if at == "substitution" and tno in (1, 2):
            if e["subType"] == "out":
                on[tno].discard(pno)
            elif e["subType"] == "in":
                on[tno].add(pno)
        # possessions
        if at in ("2pt", "3pt") and tno in (1, 2):
            poss_event(tno, 1)
        elif at == "freethrow" and tno in (1, 2):
            poss_event(tno, 0.44)
        elif at == "turnover" and tno in (1, 2):
            poss_event(tno, 1)
        elif at == "rebound" and e.get("subType") == "offensive" and tno in (1, 2):
            poss_event(tno, -1)

        pts = 0
        if e.get("success") == 1 and at in ("2pt", "3pt", "freethrow"):
            pts = {"2pt": 2, "3pt": 3, "freethrow": 1}[at]
        if pts and tno in (1, 2):
            for side in (1, 2):
                lacc[lkey(side)][1 if side == tno else 2] += pts
            for side in (1, 2):
                for p_on in on[side]:
                    a = acc[(side, p_on)]
                    if side == tno:
                        a["pf"] += pts; a["q"][min(per, 5) - 1][1] += pts
                    else:
                        a["pa"] += pts; a["q"][min(per, 5) - 1][2] += pts
            if pno:
                qpts[(tno, pno)][min(per, 5) - 1] += pts
                if at != "freethrow" and "fromturnover" in (e.get("qualifier") or []):
                    pots[(tno, pno)] += pts
        # clutch: Q4/OT, last 5 min, margin within 5 before the action
        if per >= 4 and clock_sec(e.get("clock", "10:00:00")) <= 300 and abs(margin_before) <= 5 and pno and tno in (1, 2):
            c = clutch[(tno, pno)]
            if at in ("2pt", "3pt"):
                c["fga"] += 1; c["fgm"] += e.get("success", 0)
                if at == "3pt":
                    c["tpa"] += 1; c["tpm"] += e.get("success", 0)
            if at == "freethrow":
                c["fta"] += 1; c["ftm"] += e.get("success", 0)
            c["pts"] += pts
            if at == "assist": c["ast"] += 1
            if at == "turnover": c["tov"] += 1
            if at == "rebound": c["reb"] += 1
            if at == "steal": c["stl"] += 1
        # assists
        if at == "assist" and tno in (1, 2) and pno:
            src = by_num.get(e.get("previousAction"))
            if src and src.get("pno"):
                ast_to[(tno, pno)][pid_of.get((tno, src["pno"]), "?")] += 1
                assisted_by[(tno, src["pno"])][pid_of.get((tno, pno), "?")] += 1
                sh = shots_by_num.get(src["actionNumber"])
                if sh:
                    x, y = sh["x"], sh["y"]
                    if x > 50:
                        x, y = 100 - x, 100 - y
                    ast_shots[(tno, pno)].append([round(x, 1), round(y, 1), 1 if src["actionType"] == "3pt" else 0])
                moments[(tno, pno)].append([per, e["clock"][:5], "AST", f'to {pname(src)[0][:1]}. {pname(src)[1]} ({src.get("subType") or src["actionType"]})'])
        # highlight moments
        if pno and tno in (1, 2):
            q = e.get("qualifier") or []
            if at in ("2pt", "3pt") and e.get("success") == 1:
                tag = "3PT" if at == "3pt" else ("DUNK" if "dunk" in (e.get("subType") or "") else "2PT")
                extra = [x for x in q if x in ("fastbreak", "2ndchance", "fromturnover")]
                moments[(tno, pno)].append([per, e["clock"][:5], tag, (e.get("subType") or "") + (" · " + ", ".join(extra) if extra else "")])
            elif at == "block":
                moments[(tno, pno)].append([per, e["clock"][:5], "BLK", ""])
            elif at == "steal":
                moments[(tno, pno)].append([per, e["clock"][:5], "STL", ""])
        s1, s2 = ns1, ns2

    # ---- player lines
    for k in ("1", "2"):
        tn = int(k); ok = "2" if k == "1" else "1"
        t = T[k]
        team_sec = sum(mins(p.get("sMinutes")) for p in t["pl"].values())
        for pno, p in t["pl"].items():
            sec = mins(p.get("sMinutes"))
            pid = pid_of[(tn, int(pno))]
            shots = []
            assisted_nums = {e2.get("previousAction") for e2 in pbp if e2.get("actionType") == "assist"}
            for s in t.get("shot", []):
                if s.get("pno") == int(pno):
                    x, y = s["x"], s["y"]
                    if x > 50:
                        x, y = 100 - x, 100 - y
                    ev = by_num.get(s.get("actionNumber"), {}); qq = ev.get("qualifier") or []
                    # [x, y, made, is3, period, subtype, assisted, fastbreak, 2nd chance, off turnover]
                    shots.append([round(x, 1), round(y, 1), s["r"], 1 if s["actionType"] == "3pt" else 0, s.get("per", 1), subidx(s.get("subType")),
                                  1 if s.get("actionNumber") in assisted_nums and s["r"] else 0, 1 if "fastbreak" in qq else 0,
                                  1 if "2ndchance" in qq else 0, 1 if "fromturnover" in qq else 0])
            a = acc[(tn, int(pno))]
            c = clutch[(tn, int(pno))]
            lu = []
            for (side, key), v in lacc.items():
                if side == tn and pid in key and v[0] > 0:
                    if key not in LU_IDX:
                        LU_IDX[key] = len(LU_IDX)
                    lu.append([LU_IDX[key], round(v[0]), v[1], v[2], round(v[3], 2), round(v[4], 2)])
            L = dict(
                g=gi, p=pid, tm=names[k], op=names[ok], h=1 if k == "1" else 0,
                w=1 if score[k] > score[ok] else 0, ts=score[k], os=score[ok],
                st=p.get("starter", 0), sec=sec,
                pts=p["sPoints"], fgm=p["sFieldGoalsMade"], fga=p["sFieldGoalsAttempted"],
                m2=p["sTwoPointersMade"], a2=p["sTwoPointersAttempted"],
                m3=p["sThreePointersMade"], a3=p["sThreePointersAttempted"],
                ftm=p["sFreeThrowsMade"], fta=p["sFreeThrowsAttempted"],
                orb=p["sReboundsOffensive"], drb=p["sReboundsDefensive"], reb=p["sReboundsTotal"],
                ast=p["sAssists"], tov=p["sTurnovers"], stl=p["sSteals"], blk=p["sBlocks"], blkr=p["sBlocksReceived"],
                pf=p["sFoulsPersonal"], fd=p["sFoulsOn"], pm=p["sPlusMinusPoints"],
                fbp=p["sPointsFastBreak"], pip=p["sPointsInThePaint"], scp=p["sPointsSecondChance"],
                pot=pots[(tn, int(pno))], q=qpts[(tn, int(pno))],
                on=[round(a["sec"]), a["pf"], a["pa"], round(a["posf"], 2), round(a["posa"], 2)],
                oq=[[round(v[0]), v[1], v[2]] for v in a["q"]],
                cl=[c["pts"], c["fgm"], c["fga"], c["tpm"], c["tpa"], c["ftm"], c["fta"], c["ast"], c["tov"], c["reb"], c["stl"]],
                tm_=[team_sec, tt[k]["fga"], tt[k]["fta"], tt[k]["tov"], tt[k]["oreb"], tt[k]["dreb"], tt[k]["fgm"], tt[k]["pts"],
                     tt[ok]["oreb"], tt[ok]["dreb"], tt[ok]["fga"], tt[ok]["fta"], tt[ok]["tov"], tt[ok]["pts"], tt[ok]["tpa"]],
                sh=shots, ash=ast_shots[(tn, int(pno))],
                at=dict(ast_to[(tn, int(pno))]), ab=dict(assisted_by[(tn, int(pno))]),
                mo=moments[(tn, int(pno))], lu=lu,
            )
            if sec == 0 and not L["pts"]:
                L = dict(g=gi, p=pid, tm=names[k], op=names[ok], h=L["h"], w=L["w"], ts=L["ts"], os=L["os"], dnp=1, sec=0)
            lines.append(L)

import time as _t
alias_out = {m: c for m, c in CANON.items() if m != c}
out = dict(alias=alias_out, built=_t.strftime("%Y-%m-%d"), games=games_out, players=players, lines=lines, sub=list(SUB), lu=[list(k) for k in LU_IDX],
           teams=sorted(teams))
json.dump(out, open(out_f, "w"), separators=(",", ":"), ensure_ascii=False)
print("games", len(games_out), "players", len(players), "lines", len(lines), "bytes", os.path.getsize(out_f))
print("MERGED SPELLINGS:", len(MERGES)); print("\n".join(MERGES))
unk = sorted({f'{v["first"]} {v["family"]} ({v["teams"][0]})' for pid, v in players.items()
              if v["st"] == "?" and any(l["p"] == pid and l.get("sec") for l in lines)})
if LEAGUE and not LEAGUE.get("status"): unk = []
print("UNKNOWN STATUS (played):", len(unk)); print("\n".join(unk))

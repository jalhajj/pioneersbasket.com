#!/usr/bin/env python3
"""Two-season impact rating (offense / defense, points per 100 possessions) and team-fit inputs for the Agent Hub.

A LEBRON-style estimate: ridge-regularised on/off (RAPM) from every lineup stint, shrunk toward a box-score prior.
It is PioneersBasket's own model, not the official LEBRON.

Extract last season once:   python build_impact.py extract FEEDS_DIR ids.json out_prev.json
Build (nightly):            python build_impact.py build PREV.json RAW_DIR games_list.json data.json aliases.json out_impact.json
"""
import json, os, re, sys, unicodedata, collections
import numpy as np

def norm(s):
    return re.sub(r"\s+", " ", (s or "").strip())

LEAGUE = {}  # set from league.json (next to the aliases file) for leagues other than the FLB
def _case(w):
    if w.upper().strip(".") in ("II", "III", "IV", "V"):
        return w.upper()
    if not (w.isupper() and len(w) > 1) or "." in w:
        return w
    return "-".join("'".join(y[:1].upper() + y[1:].lower() for y in x.split("'")) for x in w.split("-"))
def pname(p):
    f, fam = norm(p.get("firstName")), norm(p.get("familyName"))
    if LEAGUE.get("intl"):
        if p.get("internationalFamilyName") and not (f + fam).isascii():
            f, fam = norm(p.get("internationalFirstName")), norm(p.get("internationalFamilyName"))
        fix = LEAGUE.get("names", {}).get(f"{f} {fam}")  # games where the Latin name is missing
        if fix:
            f, fam = (fix.split(" ", 1) + [""])[:2]
        f, fam = " ".join(_case(w) for w in f.split()), " ".join(_case(w) for w in fam.split())
    return f, fam
def rawpid(first, fam):
    n = f"{norm(first)} {norm(fam)}"
    if LEAGUE.get("prefix"):
        n = unicodedata.normalize("NFKD", n).encode("ascii", "ignore").decode()
    return LEAGUE.get("prefix", "") + re.sub(r"[^a-z0-9]+", "-", n.lower()).strip("-")

def clock_sec(c):
    p = c.split(":")
    return int(p[0]) * 60 + int(p[1]) + (int(p[2]) / 100 if len(p) > 2 else 0)

def elapsed(per, clock):
    return (per - 1) * 600 + 600 - clock_sec(clock) if per <= 4 else 2400 + (per - 5) * 300 + 300 - clock_sec(clock)

def mins(s):
    if not s: return 0
    m, sec = str(s).split(":")[:2]
    return int(m) * 60 + int(sec)

BOX = ["sec", "pts", "fga", "fgm", "a3", "m3", "fta", "ftm", "orb", "drb", "ast", "stl", "blk", "tov", "pf"]

def game_stints(d):
    """Return (stints, box). stint = [home_ids(5), away_ids(5), sec, pts_h, pts_a, poss_h, poss_a]; ids are rawpids."""
    T = d["tm"]
    pid = {}
    box = {}
    for k in ("1", "2"):
        for pno, p in T[k]["pl"].items():
            rp = rawpid(*pname(p))
            pid[(int(k), int(pno))] = rp
            b = box.setdefault(rp, dict.fromkeys(BOX, 0))
            b["sec"] += mins(p.get("sMinutes"))
            for key, src in [("pts", "sPoints"), ("fga", "sFieldGoalsAttempted"), ("fgm", "sFieldGoalsMade"), ("a3", "sThreePointersAttempted"),
                             ("m3", "sThreePointersMade"), ("fta", "sFreeThrowsAttempted"), ("ftm", "sFreeThrowsMade"), ("orb", "sReboundsOffensive"),
                             ("drb", "sReboundsDefensive"), ("ast", "sAssists"), ("stl", "sSteals"), ("blk", "sBlocks"), ("tov", "sTurnovers"), ("pf", "sFoulsPersonal")]:
                b[key] += p.get(src) or 0
    on = {1: set(), 2: set()}
    for k in ("1", "2"):
        for pno, p in T[k]["pl"].items():
            if p.get("starter") == 1:
                on[int(k)].add(int(pno))
    pbp = sorted(d.get("pbp") or [], key=lambda e: e.get("actionNumber", 0))
    stints, cur, last_t = [], None, 0.0
    def key():
        return (tuple(sorted(pid.get((1, x), "?") for x in on[1])), tuple(sorted(pid.get((2, x), "?") for x in on[2])))
    def open_stint():
        h, a = key()
        return [list(h), list(a), 0.0, 0, 0, 0.0, 0.0]
    cur = open_stint()
    for e in pbp:
        at, tno, pno = e.get("actionType"), e.get("tno", 0), e.get("pno", 0)
        per = e.get("period", 1)
        if e.get("clock") and at != "game":
            t = elapsed(per, e["clock"])
            if t > last_t:
                cur[2] += t - last_t; last_t = t
        if at == "substitution" and tno in (1, 2):
            if e.get("subType") == "out": on[tno].discard(pno)
            elif e.get("subType") == "in": on[tno].add(pno)
            nk = key()
            if (tuple(cur[0]), tuple(cur[1])) != nk:
                if cur[2] > 0 or cur[3] or cur[4]: stints.append(cur)
                cur = open_stint()
            continue
        if tno not in (1, 2): continue
        w = {"2pt": 1, "3pt": 1, "freethrow": .44, "turnover": 1}.get(at, 0)
        if at == "rebound" and e.get("subType") == "offensive": w = -1
        if w: cur[5 if tno == 1 else 6] += w
        if e.get("success") == 1 and at in ("2pt", "3pt", "freethrow"):
            cur[3 if tno == 1 else 4] += {"2pt": 2, "3pt": 3, "freethrow": 1}[at]
    if cur[2] > 0 or cur[3] or cur[4]: stints.append(cur)
    return [s for s in stints if len(s[0]) == 5 and len(s[1]) == 5], box

def extract(feeds_dir, ids_file, out):
    ids = json.load(open(ids_file))
    players, idx, st, box = [], {}, [], collections.defaultdict(lambda: dict.fromkeys(BOX, 0))
    names = {}
    def I(rp):
        if rp not in idx: idx[rp] = len(players); players.append(rp)
        return idx[rp]
    n = 0
    for gid in ids:
        try: d = json.load(open(os.path.join(feeds_dir, f"{gid}.json")))
        except Exception: continue
        s, b = game_stints(d); n += 1
        for k in ("1", "2"):
            for p in d["tm"][k]["pl"].values():
                names[rawpid(p.get("firstName"), p.get("familyName"))] = [norm(p.get("firstName")), norm(p.get("familyName")), norm(d["tm"][k]["name"])]
        for x in s:
            st.append([[I(p) for p in x[0]], [I(p) for p in x[1]], round(x[2]), x[3], x[4], round(x[5], 2), round(x[6], 2)])
        for rp, v in b.items():
            for k2 in BOX: box[I(rp)][k2] += v[k2]
    json.dump(dict(season="2025-26", games=n, players=players, names=[names.get(p) for p in players], stints=st,
                   box={str(k): [v[k2] for k2 in BOX] for k, v in box.items()}), open(out, "w"), separators=(",", ":"))
    print("games", n, "stints", len(st), "players", len(players), "bytes", os.path.getsize(out))

# ---------------------------------------------------------------- build
def build(prev_f, raw_dir, games_f, data_f, alias_f, out):
    lf = os.path.join(os.path.dirname(os.path.abspath(alias_f)), "league.json")
    if os.path.exists(lf): LEAGUE.update(json.load(open(lf)))
    prev = json.load(open(prev_f)) if prev_f and os.path.exists(prev_f) else dict(players=[], stints=[], box={})
    D = json.load(open(data_f)); games = json.load(open(games_f))
    aliases = json.load(open(alias_f)) if alias_f and os.path.exists(alias_f) else {}
    canon = dict(D.get("alias", {}))  # rawpid -> current pid
    for a, b in aliases.items():
        pa, pb = rawpid(*(a.split(" ", 1) + [""])[:2]), rawpid(*(b.split(" ", 1) + [""])[:2])
        tgt = canon.get(pb, pb)
        canon.setdefault(pa, tgt); canon.setdefault(pb, tgt)
    C = lambda rp: canon.get(rp, rp)
    stints, boxes = [], collections.defaultdict(lambda: np.zeros(len(BOX)))
    rawbox = collections.defaultdict(lambda: np.zeros(len(BOX)))  # unweighted, for the numbers shown to people
    W_PREV = 0.6  # last season counts a little less than this one
    for s in prev["stints"]:
        stints.append(([C(prev["players"][i]) for i in s[0]], [C(prev["players"][i]) for i in s[1]], s[2], s[3], s[4], s[5], s[6], W_PREV))
    for k, v in prev["box"].items():
        boxes[C(prev["players"][int(k)])] += W_PREV * np.array(v, float)
        rawbox[C(prev["players"][int(k)])] += np.array(v, float)
    for g in games:
        try: d = json.load(open(os.path.join(raw_dir, f"{g[1]}.json")))
        except Exception: continue
        s, b = game_stints(d)
        for x in s: stints.append(([C(p) for p in x[0]], [C(p) for p in x[1]], x[2], x[3], x[4], x[5], x[6], 1.0))
        for rp, v in b.items():
            boxes[C(rp)] += np.array([v[k] for k in BOX], float); rawbox[C(rp)] += np.array([v[k] for k in BOX], float)
    # rows: offense of side A vs defense of side B
    rows = []
    for h, a, sec, ph, pa, qh, qa, w in stints:
        if qh > 0.5: rows.append((h, a, 100 * ph / qh, qh * w))
        if qa > 0.5: rows.append((a, h, 100 * pa / qa, qa * w))
    pl = sorted({p for r in rows for p in r[0] + r[1]})
    ix = {p: i for i, p in enumerate(pl)}; n = len(pl)
    X = np.zeros((len(rows), 2 * n)); y = np.zeros(len(rows)); wt = np.zeros(len(rows))
    for r, (off, de, val, w) in enumerate(rows):
        for p in off: X[r, ix[p]] = 1
        for p in de: X[r, n + ix[p]] = -1
        y[r] = val; wt[r] = w
    mu = np.average(y, weights=wt); yc = y - mu
    poss = np.zeros(n)
    for r, (off, de, val, w) in enumerate(rows):
        for p in off: poss[ix[p]] += w
    def ridge(lam, prior):
        A = X.T @ (X * wt[:, None]) + lam * np.eye(2 * n)
        rhs = X.T @ (wt * yc) + lam * prior
        return np.linalg.solve(A, rhs)
    LAM = 1500.0
    plain = ridge(LAM, np.zeros(2 * n))
    # box prior: regress plain O and D on per-40 box rates (weighted by minutes), then shrink toward that prediction
    feats = []
    mins40 = np.zeros(n)
    for p in pl:
        b = boxes[p]; sec = max(b[0], 1); f40 = 2400 / sec
        fga, fta = b[2], b[6]; ts = b[1] / (2 * (fga + .44 * fta)) if fga + fta > 0 else .5
        feats.append([b[1] * f40, ts, b[4] * f40, b[8] * f40, b[9] * f40, b[10] * f40, b[11] * f40, b[12] * f40, b[13] * f40, b[14] * f40, 1.0])
        mins40[ix[p]] = sec / 60
    F = np.array(feats); sw = np.sqrt(np.clip(mins40, 0, 2000))
    def fitprior(target):
        coef, *_ = np.linalg.lstsq(F * sw[:, None], target * sw, rcond=None)
        pred = F @ coef
        return np.where(mins40 >= 60, pred, pred * mins40 / 60)  # little data -> prior near average
    prior = np.concatenate([fitprior(plain[:n]), fitprior(plain[n:])])
    beta = ridge(LAM, prior)
    O, Dd = beta[:n], beta[n:]
    res = {}
    for p in pl:
        i = ix[p]
        b = boxes[p]; sec = max(b[0], 1); f40 = 2400 / sec; fga, fta = b[2], b[6]
        ts = b[1] / (2 * (fga + .44 * fta)) if fga + fta > 0 else 0
        p3s = (b[5] + .33 * 20) / (b[4] + 20)  # three-point % shrunk toward league average on low volume
        # [O, D, poss, minutes(weighted), pts40, ts, 3pa40, 3p%(shrunk), ast40, tov40, orb40, drb40, stl40, blk40, 3p% (2 seasons, real), 3pm, 3pa, minutes (real)]
        res[p] = [round(float(O[i]), 2), round(float(Dd[i]), 2), int(round(poss[i])), int(round(mins40[i])),
                  round(b[1] * f40, 1), round(ts, 3), round(b[4] * f40, 2), round(p3s, 3), round(b[10] * f40, 2), round(b[13] * f40, 2),
                  round(b[8] * f40, 2), round(b[9] * f40, 2), round(b[11] * f40, 2), round(b[12] * f40, 2),
                  round(rawbox[p][5] / rawbox[p][4], 3) if rawbox[p][4] else None, int(rawbox[p][5]), int(rawbox[p][4]), int(rawbox[p][0] // 60)]
    # ---------------- team needs, this season only
    teams = collections.defaultdict(lambda: collections.Counter())
    rim = collections.defaultdict(lambda: [0, 0])
    def zone_ra(x, y):
        a, c = x * .28, y * .15
        return ((a - 1.575) ** 2 + (c - 7.5) ** 2) ** .5 < 1.25
    seen = set()
    for l in D["lines"]:
        if l.get("dnp"): continue
        t = teams[l["tm"]]
        for k in ("pts", "fga", "fgm", "a3", "m3", "fta", "ftm", "orb", "drb", "ast", "stl", "blk", "tov"):
            t[k] += l.get(k, 0)
        o = teams[l["op"]]
        for k in ("pts", "fga", "fgm", "a3", "m3", "fta", "ftm", "orb", "drb", "ast", "tov"):
            o["opp_" + k] += l.get(k, 0)
        for sh in l["sh"]:
            if not sh[3] and zone_ra(sh[0], sh[1]):
                rim[l["op"]][0] += sh[2]; rim[l["op"]][1] += 1
        if (l["g"], l["tm"]) not in seen:
            seen.add((l["g"], l["tm"])); t["gp"] += 1; t["w"] += l["w"]
    tp = {}
    for tm, t in teams.items():
        poss = t["fga"] + .44 * t["fta"] - t["orb"] + t["tov"]; oposs = t["opp_fga"] + .44 * t["opp_fta"] - t["opp_orb"] + t["opp_tov"]
        fs = [pl for pl in D["players"].values() if tm in pl["teams"]]
        tp[tm] = dict(gp=t["gp"], w=t["w"], ortg=100 * t["pts"] / poss, drtg=100 * t["opp_pts"] / oposs, p3=t["m3"] / max(t["a3"], 1),
                      m3g=t["m3"] / t["gp"], orb=t["orb"] / max(t["orb"] + t["opp_drb"], 1), drb=t["drb"] / max(t["drb"] + t["opp_orb"], 1),
                      tov=t["tov"] / poss, ast=t["ast"] / max(t["fgm"], 1), opp3=t["opp_m3"] / max(t["opp_a3"], 1),
                      rimfg=rim[tm][0] / max(rim[tm][1], 1), blk=t["blk"] / t["gp"], stl=t["stl"] / t["gp"], forced=t["opp_tov"] / oposs,
                      foreign=sum(1 for pid, pl_ in D["players"].items() if tm in pl_["teams"] and pl_["st"] == "F" and any(l["p"] == pid and not l.get("dnp") for l in D["lines"])))
    json.dump(dict(model=LEAGUE.get("impact_label") or "lebron-style RAPM with box prior, 2025-26 (x0.6) + 2026-27", lam=LAM, league_ortg=round(float(mu), 1),
                   players=res, teams={k: {a: round(b, 4) if isinstance(b, float) else b for a, b in v.items()} for k, v in tp.items()}),
              open(out, "w"), separators=(",", ":"))
    print("players rated", len(res), "rows", len(rows), "league pts/100", round(float(mu), 1))

if __name__ == "__main__":
    if sys.argv[1] == "extract":
        extract(*sys.argv[2:5])
    else:
        build(*sys.argv[2:8])

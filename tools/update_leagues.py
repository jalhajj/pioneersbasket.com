#!/usr/bin/env python3
"""Agent Hub: nightly update of the other leagues (Genius LiveStats).

Each league lives in tools/leagues/<code>/:
  league.json   names, Genius page prefix (ESAKE, QBL, SBL...), accepted competition ids, team names/colours
  status.json   local/foreign flags (empty until confirmed)
  known.json    every game found so far: {gid: {date, home, away, done}}
  state.json    {"scan_to": highest id already scanned}

Every run:
  1. find the current top of the Genius id range (data.json probes),
  2. scan the new ids with each league's page prefix (a page only shows its competition id with the right prefix),
  3. download finished games, label rounds (a team already seen in a round opens the next one),
  4. build leagues/<code>/data.json and impact.json with the FLB builders, and write leagues.json for the app.

python update_leagues.py --tools tools --work work --out build_site
"""
import argparse, glob, json, os, re, subprocess, sys, time, concurrent.futures as cf
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nbl  # NBL: own feed (Sportradar/Synergy via the NBL site), converted to the Genius shape

GEN_DATA = "https://fibalivestats.dcd.shared.geniussports.com/data/{}/data.json"
GEN_PAGE = "https://fibalivestats.dcd.shared.geniussports.com/u/{}/{}/"

def curl(url, dest=None, timeout=40):
    cmd = ["curl", "-s", "-m", str(timeout), "--retry", "2", "-w", "%{http_code}"] + (["-o", dest] if dest else ["-o", "-"]) + [url]
    r = subprocess.run(cmd, capture_output=True, text=not dest)
    if dest:
        return int(r.stdout or 0)
    return int(r.stdout[-3:] or 0), r.stdout[:-3]

def page(prefix, gid):
    code, h = curl(GEN_PAGE.format(prefix, gid), timeout=30)
    if code != 200:
        return None
    m = re.search(r"page_comp_id_(\d+)", h)
    if not m:
        return None
    t = re.search(r'twitter:title" content="(.*?) v (.*?)"', h)
    dt = re.search(r"Tip off:.*?(\d{1,2})/(\d{1,2})/(\d{2})\b", h, re.S)
    return dict(comp=m.group(1), home=t.group(1).strip() if t else "", away=t.group(2).strip() if t else "",
                date=f"20{dt.group(3)}-{int(dt.group(2)):02d}-{int(dt.group(1)):02d}" if dt else None)

def finished(d):
    try:
        pbp = d.get("pbp") or []
        if len(pbp) < 100 or d["tm"]["1"]["score"] == d["tm"]["2"]["score"]:
            return False
        if any(e.get("actionType") == "game" and e.get("subType") == "end" for e in pbp):
            return True
        return d["period"] >= 4 and str(d["clock"]).startswith("00:00")
    except Exception:
        return False

def frontier(start):
    """Highest id with a data.json, probing upward in steps of 100 until 2,000 ids in a row are empty."""
    top, miss, i = start, 0, start
    while miss < 20:
        i += 100
        if curl(GEN_DATA.format(i), "/dev/null", timeout=20) == 200:
            top, miss = i, 0
        else:
            miss += 1
    return top

def build_league(L, games, raw, a, R, ldir, builder, impact, app_meta):
    c = L["code"]
    R["games"] = len(games)
    out_dir = os.path.join(a.out, "leagues", c); os.makedirs(out_dir, exist_ok=True)
    gf = os.path.join(a.work, c, "games_list.json"); json.dump(games, open(gf, "w"))
    status_f = os.path.join(ldir(L), "status.json")
    r = subprocess.run([sys.executable, builder, raw, gf, status_f, os.path.join(out_dir, "data.json")], capture_output=True, text=True)
    R["build"] = (r.stdout.strip().splitlines() or [""])[0] if not r.returncode else "FAILED: " + r.stderr[-400:]
    if not r.returncode:
        mo = r.stdout.splitlines(); i = next((k for k, l in enumerate(mo) if l.startswith("MERGED SPELLINGS")), None)
        j = next((k for k, l in enumerate(mo) if l.startswith("UNKNOWN STATUS")), None)
        R["merged_spellings"] = mo[i + 1:j] if i is not None and j is not None else []
        prev = os.path.join(ldir(L), "impact_prev.json")
        ri = subprocess.run([sys.executable, impact, "build", prev, raw, gf, os.path.join(out_dir, "data.json"),
                             os.path.join(ldir(L), "player_aliases.json"), os.path.join(out_dir, "impact.json")], capture_output=True, text=True)
        R["impact"] = (ri.stdout.strip().splitlines() or [""])[-1] if not ri.returncode else "FAILED: " + ri.stderr[-300:]

    if games and not r.returncode:
        app_meta.append({k: L.get(k) for k in ("code", "name", "full", "short", "season", "tag", "tagAr", "status", "impact_span")}
                        | dict(dir=f"leagues/{c}/", teams=L.get("team_meta", {}), games=len(games), last=games[-1][2]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tools", required=True); ap.add_argument("--work", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--no-scan", action="store_true", help="only refresh known games")
    a = ap.parse_args()
    report = {"leagues": {}}
    tools = os.path.abspath(a.tools)
    builder, impact = os.path.join(tools, "build_data.py"), os.path.join(tools, "build_impact.py")
    leagues = sorted((json.load(open(f)) for f in glob.glob(os.path.join(tools, "leagues", "*", "league.json"))), key=lambda L: L.get("order", 9))
    gen = [L for L in leagues if L.get("source", "genius") == "genius"]
    ldir = lambda L: os.path.join(tools, "leagues", L["code"])
    known = {L["code"]: (json.load(open(os.path.join(ldir(L), "known.json"))) if os.path.exists(os.path.join(ldir(L), "known.json")) else {}) for L in leagues}
    state = {L["code"]: (json.load(open(os.path.join(ldir(L), "state.json"))) if os.path.exists(os.path.join(ldir(L), "state.json")) else {}) for L in leagues}

    # 1-2. scan new ids
    if not a.no_scan and gen:
        start = max([int(s.get("scan_to", 0)) for s in state.values()] + [int(g) for k in known.values() for g in k] + [2960000])
        top = frontier(start - 2000)
        hi = top + 2000
        report["frontier"] = top
        for L in gen:
            lo = int(state[L["code"]].get("scan_to") or hi - 3000) - 800
            ids = [i for i in range(lo, hi + 1) if str(i) not in known[L["code"]]]
            other = {}
            with cf.ThreadPoolExecutor(32) as ex:
                for gid, pg in zip(ids, ex.map(lambda i: page(L["genius_prefix"], i), ids)):
                    if not pg:
                        continue
                    if pg["comp"] in L["comps"]:
                        known[L["code"]][str(gid)] = dict(date=pg["date"], home=pg["home"], away=pg["away"], done=False)
                    else:
                        other.setdefault(pg["comp"], []).append(gid)
            state[L["code"]]["scan_to"] = hi
            report["leagues"].setdefault(L["code"], {})["scanned"] = f"{lo}-{hi}"
            if other:  # e.g. next season or a cup of the same federation: report, never add silently
                report["leagues"][L["code"]]["other_competitions"] = {c: [min(v), max(v), len(v)] for c, v in other.items()}

    # 3-4. download, label, build
    app_meta = []
    for L in leagues:
        c = L["code"]; K = known[c]; R = report["leagues"].setdefault(c, {})
        raw = os.path.join(a.work, c, "raw"); os.makedirs(raw, exist_ok=True)
        new = []
        if L.get("source") == "nbl":
            games = nbl.update(L, os.path.join(a.work, c), R)
            R["games"] = len(games)
            build_league(L, games, raw, a, R, ldir, builder, impact, app_meta)
            continue
        def get(gid):
            p = os.path.join(raw, f"{gid}.json")
            if not (K[gid].get("done") and os.path.exists(p)):
                if curl(GEN_DATA.format(gid), p) != 200:
                    return gid, None
            try:
                return gid, json.load(open(p))
            except Exception:
                return gid, None
        with cf.ThreadPoolExecutor(16) as ex:
            got = dict(ex.map(get, list(K)))
        done = []
        for gid, d in got.items():
            if d and finished(d):
                if not K[gid].get("done"):
                    new.append(f'{K[gid].get("date")} {d["tm"]["1"]["name"]} {d["tm"]["1"]["score"]}-{d["tm"]["2"]["score"]} {d["tm"]["2"]["name"]} ({gid})')
                K[gid]["done"] = True
                done.append(gid)
        # rounds (the feeds carry none): chronological, each game goes to the first round where neither team has
        # played yet and that is not full (teams // 2 games), so postponed games fall back into their own round
        done.sort(key=lambda g: (K[g].get("date") or "9999", int(g)))
        nteams = len({got[g]["tm"][k]["name"] for g in done for k in ("1", "2")}) or 2
        rounds, games = {}, []
        for gid in done:
            d = got[gid]; tms = {d["tm"]["1"]["name"], d["tm"]["2"]["name"]}
            r = 1
            while rounds.get(r) and (tms & rounds[r][0] or rounds[r][1] >= nteams // 2):
                r += 1
            s = rounds.setdefault(r, [set(), 0]); s[0] |= tms; s[1] += 1
            games.append([f"R{r} G{s[1]}", gid, K[gid].get("date") or "", None, None])
        games.sort(key=lambda x: (int(x[0][1:].split(" ")[0]), int(x[0].split("G")[1])))
        R["new_games"] = new
        build_league(L, games, raw, a, R, ldir, builder, impact, app_meta)
        json.dump(K, open(os.path.join(ldir(L), "known.json"), "w"), indent=0)
        json.dump(state[c], open(os.path.join(ldir(L), "state.json"), "w"))
    json.dump(dict(updated=time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), leagues=app_meta), open(os.path.join(a.out, "leagues.json"), "w"),
              ensure_ascii=False, separators=(",", ":"))
    json.dump(report, open(os.path.join(a.work, "leagues_report.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps(report, indent=1, ensure_ascii=False))

if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""FLB Agent Hub: automatic update.

Plan A: LeBasket (247hoops.com, plain HTTP) gives every 2026-27 game: schedule, venue, score, Genius id, YouTube.
Plan B: if LeBasket fails (or misses a Genius id), scan Genius LiveStats ids near the last known id for
        pages of competition 50344 (FLB Men First Division 2026-27) and keep finished games.

python update.py --work DIR --known known_games.json --status player_status.json --build build_data.py --out SITE_DIR
Writes SITE_DIR/data.json, SITE_DIR/schedule.json, DIR/known_games.json (updated), DIR/report.json.
"""
import argparse, json, os, re, subprocess, sys, time, urllib.request, concurrent.futures as cf

LEB = "http://247hoops.com/ksa_json_cid_all_games_ranked.php?c_id=129"
GEN_DATA = "https://fibalivestats.dcd.shared.geniussports.com/data/{}/data.json"
GEN_PAGE = "https://fibalivestats.dcd.shared.geniussports.com/u/FLB/{}/"
COMP = "50344"
TEAM = {"Antounieh": "Antonine", "Antranik": "Antranik Beirut", "Batroun": "Chabeb El Batroun", "Homenetmen": "Homentmen",
        "Hoops": "Hoops Men Club", "NSA": "N.S.A", "Atlas": "Atlas", "Beirut": "Beirut", "Central": "Central",
        "Riyadi": "Riyadi", "Sagesse": "Sagesse"}

def curl(url, dest=None, timeout=60):
    cmd = ["curl", "-s", "-m", str(timeout), "--retry", "2", "-A", "okhttp/4.12.0", "-w", "%{http_code}"]
    cmd += (["-o", dest] if dest else ["-o", "-"])
    r = subprocess.run(cmd + [url], capture_output=True, text=not dest)
    if dest:
        return int(r.stdout or 0)
    out = r.stdout
    return int(out[-3:] or 0), out[:-3]

def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)

def feed(work, gid, force=False):
    p = os.path.join(work, "raw", f"{gid}.json")
    if force or not os.path.exists(p) or os.path.getsize(p) < 2000:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        code = curl(GEN_DATA.format(gid), p)
        if code != 200:
            return None
    try:
        return json.load(open(p))
    except Exception:
        return None

def finished(d):
    try:
        return d["period"] >= 4 and d["clock"].startswith("00:00") and d["tm"]["1"]["score"] != d["tm"]["2"]["score"]
    except Exception:
        return False

def plan_a(report):
    code, txt = curl(LEB)
    if code != 200:
        report["plan_a"] = f"LeBasket HTTP {code}"
        return None
    try:
        rows = [g for g in walk(json.loads(txt)) if "m_id" in g]
    except Exception as e:
        report["plan_a"] = f"LeBasket bad JSON: {e}"
        return None
    report["plan_a"] = f"ok, {len(rows)} games"
    return rows

def plan_b(work, known, report, span=120):
    """Scan Genius pages after the highest known id; return {gid: (home, away)} for comp 50344 pages."""
    top = max([int(k) for k in known] + [2960956])
    ids = range(top - 10, top + span)
    found = {}
    def one(i):
        code, h = curl(GEN_PAGE.format(i), timeout=30)
        if code != 200 or f"page_comp_id_{COMP}" not in h:
            return None
        t = re.search(r'twitter:title" content="(.*?) v (.*?)"', h)
        dt = re.search(r"Tip off:.*?(\d{1,2})/(\d{1,2})/(\d{2})", h, re.S)
        date = f"20{dt.group(3)}-{int(dt.group(2)):02d}-{int(dt.group(1)):02d}" if dt else None
        return i, ((t.group(1).strip(), t.group(2).strip()) if t else ("", ""), date)
    with cf.ThreadPoolExecutor(12) as ex:
        for res in ex.map(one, ids):
            if res:
                found[str(res[0])] = res[1]
    report["plan_b"] = f"scanned {ids.start}-{ids.stop - 1}: {len(found)} FLB pages"
    return found

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True); ap.add_argument("--known", required=True)
    ap.add_argument("--status", required=True); ap.add_argument("--build", required=True)
    ap.add_argument("--out", required=True); ap.add_argument("--force-plan-b", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True); os.makedirs(a.out, exist_ok=True)
    report = {"new_games": [], "warnings": []}
    known = json.load(open(a.known))  # {gid: {label, date, yt, round}}

    rows = None if a.force_plan_b else plan_a(report)
    schedule = []
    played = {}  # gid -> dict(date, round, yt, leb_score)
    if rows:
        for g in rows:
            home, away = TEAM.get(g["team_a"], g["team_a"]), TEAM.get(g["team_b"], g["team_b"])
            yt = g.get("youtube") or ""
            yt = f"https://www.youtube.com/watch?v={yt}" if re.fullmatch(r"[\w-]{6,20}", yt or "") else None
            rnd = g.get("round_id")
            if g.get("status") == -1 and g.get("feed_fiba"):
                played[str(g["feed_fiba"])] = dict(date=g["match_date"], round=rnd, yt=yt, home=home, away=away,
                                                   score=[g.get("team_a_result"), g.get("team_b_result")], t=g["UTC_match_time"])
            elif g.get("status") == -1:
                report["warnings"].append(f"LeBasket shows {home}-{away} {g['match_date']} as played but has no Genius id yet")
            if g.get("status") == 0:
                schedule.append(dict(date=g["match_date"], time=(g.get("match_time") or "")[:5], utc=g.get("UTC_match_time"),
                                     round=rnd, home=home, away=away, venue=g.get("venue") or "", gid=str(g.get("feed_fiba") or "")))
    # Plan B: always scan a little (catches games LeBasket hasn't linked yet); the only source if Plan A failed
    if not rows or report["warnings"] or a.force_plan_b:
        for gid, ((h, aw), bdate) in plan_b(a.work, set(known) | set(played), report).items():
            if gid in played or gid in known:
                continue
            d = feed(a.work, gid, force=True)
            if d and finished(d):
                played[gid] = dict(date=bdate, round=None, yt=None, home=d["tm"]["1"]["name"], away=d["tm"]["2"]["name"],
                                   score=None, t=bdate)
    # merge with known games (known keeps labels; LeBasket fills date/youtube/score)
    for gid, k in known.items():
        p = played.setdefault(gid, dict(date=k.get("date"), round=k.get("round"), yt=k.get("yt"), score=k.get("score"), t=None))
        p["label"] = k["label"]
        p["date"] = p.get("date") or k.get("date"); p["yt"] = p.get("yt") or k.get("yt")
    # new games: download, label by round and tip-off order
    per_round = {}
    for gid, p in played.items():
        if p.get("label"):
            m = re.match(r"R(\d+) G(\d+)", p["label"])
            if m:
                per_round[int(m.group(1))] = max(per_round.get(int(m.group(1)), 0), int(m.group(2)))
    round_teams = {}
    for gid, p in played.items():
        if p.get("label"):
            d0 = feed(a.work, gid)
            if d0:
                round_teams.setdefault(int(re.match(r"R(\d+)", p["label"]).group(1)), set()).update({d0["tm"]["1"]["name"], d0["tm"]["2"]["name"]})
    for gid, p in sorted(played.items(), key=lambda kv: (kv[1].get("t") or "9", int(kv[0]))):
        d = feed(a.work, gid, force=not p.get("label"))
        if not d:
            report["warnings"].append(f"Genius feed {gid} not available yet"); continue
        if not p.get("label"):
            rnd = p.get("round")
            if rnd is None:  # Plan B: each team plays once per round, so a team already seen in the last round opens the next one
                rnd = max(round_teams) if round_teams else 1
                if {d["tm"]["1"]["name"], d["tm"]["2"]["name"]} & round_teams.get(rnd, set()):
                    rnd += 1
                report["warnings"].append(f"{gid}: round from Plan B guess = R{rnd} (check)")
            round_teams.setdefault(rnd, set()).update({d["tm"]["1"]["name"], d["tm"]["2"]["name"]})
            per_round[rnd] = per_round.get(rnd, 0) + 1
            p["label"] = f"R{rnd} G{per_round[rnd]}"
            if not p.get("date"):
                p["date"] = time.strftime("%Y-%m-%d")
            report["new_games"].append(f'{p["label"]} {d["tm"]["1"]["name"]} {d["tm"]["1"]["score"]}-{d["tm"]["2"]["score"]} {d["tm"]["2"]["name"]} ({gid})')
        fs = [d["tm"]["1"]["score"], d["tm"]["2"]["score"]]
        p["final"] = p["score"] if p.get("score") and list(p["score"]) != fs and all(p["score"]) else None
        if p["final"] and gid not in known:
            report["warnings"].append(f'{p["label"]} ({gid}): feed ends {fs[0]}-{fs[1]}, official {p["final"][0]}-{p["final"][1]} (using official)')
    games = sorted(([p["label"], gid, p["date"], p.get("yt"), p.get("final")] for gid, p in played.items() if os.path.exists(os.path.join(a.work, "raw", f"{gid}.json"))),
                   key=lambda r: (int(re.match(r"R(\d+)", r[0]).group(1)), int(re.search(r"G(\d+)", r[0]).group(1))))
    gf = os.path.join(a.work, "games_list.json"); json.dump(games, open(gf, "w"), indent=0)
    # rebuild dataset with the toolkit script
    r = subprocess.run([sys.executable, a.build, os.path.join(a.work, "raw"), gf, a.status, os.path.join(a.out, "data.json")], capture_output=True, text=True)
    report["build"] = r.stdout.strip().splitlines()[:1] + ([r.stderr[-500:]] if r.returncode else [])
    out_lines = r.stdout.splitlines()
    cut = next((i for i, l in enumerate(out_lines) if l.startswith("UNKNOWN STATUS")), None)
    unknown = [l for l in out_lines[cut + 1:] if l.strip()] if cut is not None else []
    mcut = next((i for i, l in enumerate(out_lines) if l.startswith("MERGED SPELLINGS")), None)
    report["merged_spellings"] = out_lines[mcut + 1:cut] if mcut is not None and cut is not None else []
    report["unknown_status"] = unknown
    # two-season impact ratings + team needs (needs impact_prev.json and build_impact.py next to the builder)
    here = os.path.dirname(os.path.abspath(a.build))
    imp_script = next((os.path.join(here, f) for f in ("build_impact.py", "agent_hub_build_impact.py") if os.path.exists(os.path.join(here, f))), None)
    imp_prev = next((os.path.join(here, f) for f in ("impact_prev.json", "agent_hub_impact_prev.json") if os.path.exists(os.path.join(here, f))), None)
    alias_f = os.path.join(os.path.dirname(os.path.abspath(a.status)), "player_aliases.json")
    if imp_script and imp_prev and not r.returncode:
        ri = subprocess.run([sys.executable, imp_script, "build", imp_prev, os.path.join(a.work, "raw"), gf, os.path.join(a.out, "data.json"), alias_f,
                             os.path.join(a.out, "impact.json")], capture_output=True, text=True)
        report["impact"] = (ri.stdout.strip().splitlines() or [""])[-1] if not ri.returncode else "FAILED: " + ri.stderr[-300:]
    else:
        report["impact"] = "skipped (impact files not found)"
    schedule.sort(key=lambda s: s.get("utc") or s["date"])
    json.dump(dict(updated=time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), games=schedule), open(os.path.join(a.out, "schedule.json"), "w"), separators=(",", ":"))
    # update known
    new_known = {gid: dict(label=p["label"], date=p["date"], yt=p.get("yt"), round=p.get("round"), score=p.get("final") or p.get("score"))
                 for gid, p in played.items() if p.get("label")}
    json.dump(new_known, open(os.path.join(a.work, "known_games.json"), "w"), indent=0)
    json.dump(report, open(os.path.join(a.work, "report.json"), "w"), indent=1)
    print(json.dumps(report, indent=1))

if __name__ == "__main__":
    main()

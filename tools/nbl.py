#!/usr/bin/env python3
"""NBL (Australia) for the Agent Hub: the NBL site's own match feed -> the Genius-style game file our builders read.

The NBL left Genius for Sportradar/Synergy in 2025. Its site serves
  schedule: https://schedule.nbl.com.au/api/calendar/schedule?league=nbl&year=YYYY
  match:    https://schedule.nbl.com.au/api/calendar/match?match=<uuid>&league=nbl
with play-by-play (subs, assists, shots with x/y in the same 0-100 court frame as Genius) and box scores.
It has no fast-break / second-chance / points-off-turnover tags or points in the paint: they are derived here from the
order of events (possession tracking), so they are our estimate, not official numbers.
"""
import json, math, os, subprocess, datetime as dt
try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None

BASE = "https://schedule.nbl.com.au/api/calendar"
FAST_BREAK_SEC = 8  # shot within 8 s of winning the ball on a live-ball change (defensive rebound, steal)

def fetch(url, dest, timeout=120):
    for _ in range(4):
        r = subprocess.run(["curl", "-s", "-m", str(timeout), "--retry", "2", "-H", "Accept: application/json",
                            "-A", "Mozilla/5.0", "-o", dest, "-w", "%{http_code}", url], capture_output=True, text=True)
        if r.stdout.strip() == "200":
            try:
                json.load(open(dest)); return True
            except Exception:
                pass
    return False

def schedule(year, dest):
    if not fetch(f"{BASE}/schedule?league=nbl&year={year}", dest):
        return []
    return json.load(open(dest)).get("matches", [])

def local_date(m):
    ms = m.get("starts_at_ms")
    if not ms:
        return (m.get("start_time") or "")[:10]
    t = dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc)
    if ZoneInfo:
        t = t.astimezone(ZoneInfo("Australia/Sydney"))
    return t.strftime("%Y-%m-%d")

def _per(e):
    """Overtime comes as period 11, 12... in this feed: map to 5, 6..."""
    p = int(e.get("period") or 1)
    return p - 6 if p >= 11 else p

def _sec(clock):
    if not clock:
        return None
    p = str(clock).split(":")
    try:
        if len(p) == 3:  # HH:MM:SS from the header clock
            return int(p[0]) * 3600 + int(p[1]) * 60 + float(p[2])
        return int(p[0]) * 60 + float(p[1])
    except ValueError:
        return None

def _elapsed(per, clock):
    s = _sec(clock)
    if s is None:
        return None
    return (per - 1) * 600 + 600 - s if per <= 4 else 2400 + (per - 5) * 300 + 300 - s

def _mmss(v):
    s = str(v or "0:00")
    p = s.split(":")
    if len(p) == 3:  # HH:MM:SS
        return f"{int(p[0]) * 60 + int(p[1])}:{int(float(p[2])):02d}"
    if len(p) == 2:
        return f"{int(p[0])}:{int(float(p[1])):02d}"
    return "0:00"

def _in_paint(x, y):
    if x > 50:
        x, y = 100 - x, 100 - y
    return x * .28 <= 5.8 and abs(y - 50) * .15 <= 2.45

def convert(src):
    """NBL match JSON -> dict shaped like a Genius data.json (tm, pbp, shots) for build_data.py / build_impact.py."""
    m = src["match"] if "match" in src else src
    home, away = m["home_team"], m["away_team"]
    tno_of = {home["id"]: 1, away["id"]: 2}
    for t in (home, away):
        if t.get("external_id"): tno_of[t["external_id"]] = tno_of[t["id"]]
    T = {"1": dict(name=home["name"], nameInternational=home["name"], code=home.get("team_code"), score=int(m.get("home_score") or 0), pl={}, shot=[]),
         "2": dict(name=away["name"], nameInternational=away["name"], code=away.get("team_code"), score=int(m.get("away_score") or 0), pl={}, shot=[])}
    pno_of = {}  # (tno, person id) -> pno
    def pno(tno, pid, first="", last="", jersey="", pos=""):
        k = (tno, pid)
        if k not in pno_of:
            pno_of[k] = len([1 for x in pno_of if x[0] == tno]) + 1
            T[str(tno)]["pl"][str(pno_of[k])] = dict(firstName=first, familyName=last, shirtNumber=jersey, playingPosition=pos or "",
                                                       starter=0, sMinutes="0:00", sPoints=0)
        return pno_of[k]
    # box score (period "0" = whole game)
    for s in m.get("player_match_statistics") or []:
        if str(s.get("period", "0")) != "0":
            continue
        pl = s.get("player") or {}; tm = s.get("team") or {}
        tno = tno_of.get(tm.get("id")) or tno_of.get(tm.get("external_id"))
        if not tno:
            continue
        n = pno(tno, pl.get("id") or pl.get("external_id"), pl.get("first_name") or "", pl.get("last_name") or "", str(s.get("jersey_number") or pl.get("jersey_number") or ""), s.get("playing_position") or pl.get("playing_position") or "")
        p = T[str(tno)]["pl"][str(n)]
        g = lambda k: int(s.get(k) or 0)
        p.update(starter=1 if s.get("starter") else 0, sMinutes=_mmss(s.get("minutes")), sPoints=g("points"),
                 sFieldGoalsMade=g("field_goals_made"), sFieldGoalsAttempted=g("field_goals_attempted"),
                 sTwoPointersMade=g("two_points_made"), sTwoPointersAttempted=g("two_points_attempted"),
                 sThreePointersMade=g("three_points_made"), sThreePointersAttempted=g("three_points_attempted"),
                 sFreeThrowsMade=g("free_throws_made"), sFreeThrowsAttempted=g("free_throws_attempted"),
                 sReboundsOffensive=g("offensive_rebounds"), sReboundsDefensive=g("defensive_rebounds"), sReboundsTotal=g("rebounds"),
                 sAssists=g("assists"), sTurnovers=g("turnovers"), sSteals=g("steals"), sBlocks=g("blocks"), sBlocksReceived=0,
                 sFoulsPersonal=g("personal_fouls"), sFoulsOn=0, sPlusMinusPoints=g("plus_minus"),
                 sPointsFastBreak=0, sPointsInThePaint=0, sPointsSecondChance=0)
    # play-by-play
    # the feed's action ids are not always in game order (late corrections): sort by period and game clock first
    def _order(e):
        per = _per(e)
        if e.get("action_type") == "fixture":
            return (0 if (e.get("sub_type") or "") == "Start" else 99, 0, e.get("action_id") or 0)
        t = _elapsed(per, (e.get("clock") or "")[:5])
        return (per, t if t is not None else -1, e.get("action_id") or 0)
    raw = sorted(m.get("play_by_play") or [], key=_order)
    pbp, s1, s2 = [], 0, 0
    poss, kind, start, oreb = 0, "start", 0.0, False
    last_fg = {1: None, 2: None}  # last made field goal per team (for assists)
    last_miss = {1: None, 2: None}  # last missed field goal per team (for blocks)
    for e in raw:
        at, st = e.get("action_type"), e.get("sub_type")
        per = _per(e)
        tm = e.get("team") or {}
        tno = tno_of.get(tm.get("id")) or tno_of.get(tm.get("external_id")) or 0
        pl = e.get("player") or {}
        pid = e.get("personId") or pl.get("id")
        n = pno(tno, pid, pl.get("first_name") or "", pl.get("last_name") or "", str(pl.get("jersey_number") or ""), pl.get("playing_position") or "") if tno and pid else 0
        clock = (e.get("clock") or "")[:5]
        t = _elapsed(per, clock) if clock else None
        ev = dict(actionNumber=len(pbp) + 1, period=per, clock=(clock + ":00") if clock else "", tno=tno, pno=n,
                  firstName=pl.get("first_name") or "", familyName=pl.get("last_name") or "", qualifier=[])
        made = bool(e.get("success"))
        if at in ("2pt", "3pt"):
            q = []
            if tno == poss:
                if kind in ("dreb", "tov") and t is not None and t - start <= FAST_BREAK_SEC: q.append("fastbreak")
                if oreb: q.append("2ndchance")
                if kind == "tov": q.append("fromturnover")
            ev.update(actionType=at, subType=(st or "").lower().replace(" ", ""), success=1 if made else 0, qualifier=q)
            c = e.get("coordinates") or {}
            if "x" in c and n:
                T[str(tno)]["shot"].append(dict(actionNumber=ev["actionNumber"], x=float(c["x"]), y=float(c["y"]), r=1 if made else 0,
                                                 actionType=at, per=per, subType=ev["subType"], pno=n))
            if made:
                pts = 2 if at == "2pt" else 3
                if tno == 1: s1 += pts
                else: s2 += pts
                last_fg[tno] = ev
                p = T[str(tno)]["pl"].get(str(n))
                if p is not None:
                    if "fastbreak" in q: p["sPointsFastBreak"] = p.get("sPointsFastBreak", 0) + pts
                    if "2ndchance" in q: p["sPointsSecondChance"] = p.get("sPointsSecondChance", 0) + pts
                    if at == "2pt" and "x" in c and _in_paint(float(c["x"]), float(c["y"])): p["sPointsInThePaint"] = p.get("sPointsInThePaint", 0) + pts
                poss, kind, start, oreb = 3 - tno, "inbound", t or start, False
            else:
                last_miss[tno] = ev
        elif at == "freeThrow":
            ev.update(actionType="freethrow", subType=(st or "").lower(), success=1 if made else 0,
                      qualifier=(["fastbreak"] if tno == poss and kind in ("dreb", "tov") and t is not None and t - start <= FAST_BREAK_SEC else []) +
                                (["2ndchance"] if tno == poss and oreb else []) + (["fromturnover"] if tno == poss and kind == "tov" else []))
            if made:
                if tno == 1: s1 += 1
                else: s2 += 1
                p = T[str(tno)]["pl"].get(str(n))
                if p is not None:
                    if "fastbreak" in ev["qualifier"]: p["sPointsFastBreak"] = p.get("sPointsFastBreak", 0) + 1
                    if "2ndchance" in ev["qualifier"]: p["sPointsSecondChance"] = p.get("sPointsSecondChance", 0) + 1
            st_ = (st or "")
            if len(st_) == 4 and st_[0] == st_[3] and made:  # last free throw made -> ball to the other team
                poss, kind, start, oreb = 3 - tno, "inbound", t or start, False
        elif at == "assist":
            ev.update(actionType="assist", subType="")
            src = last_fg.get(tno)
            if src: ev["previousAction"] = src["actionNumber"]
        elif at == "rebound":
            sub = "offensive" if (st or "").lower().startswith("off") else "defensive"
            ev.update(actionType="rebound", subType=sub)
            if tno:
                if sub == "offensive":
                    oreb = True; poss = tno
                else:
                    poss, kind, start, oreb = tno, "dreb", t or start, False
        elif at == "turnover":
            ev.update(actionType="turnover", subType=(st or "").lower())
            if tno: poss, kind, start, oreb = 3 - tno, "tov", t or start, False
        elif at == "steal":
            ev.update(actionType="steal", subType="")
            if tno: poss, kind, start, oreb = tno, "tov", t or start, False
        elif at == "block":
            ev.update(actionType="block", subType="")
            vic = last_miss.get(3 - tno) if tno else None
            if vic and vic.get("pno"):
                p = T[str(3 - tno)]["pl"].get(str(vic["pno"]))
                if p is not None: p["sBlocksReceived"] = p.get("sBlocksReceived", 0) + 1
        elif at == "foul":
            if (st or "") == "Drawn":
                p = T[str(tno)]["pl"].get(str(n)) if tno else None
                if p is not None: p["sFoulsOn"] = p.get("sFoulsOn", 0) + 1
                ev.update(actionType="foulon", subType="")
            else:
                ev.update(actionType="foul", subType=(st or "").lower())
        elif at == "substitution":
            ev.update(actionType="substitution", subType="in" if (st or "").lower() == "in" else "out")
        elif at == "period":
            ev.update(actionType="period", subType=(st or "").lower(), tno=0, pno=0)
            if (st or "").lower() == "start":
                poss, kind, start, oreb = 0, "start", t or 0.0, False
        elif at == "fixture":
            ev.update(actionType="game", subType=(st or "").lower(), tno=0, pno=0)
        elif at == "jumpBall":
            ev.update(actionType="jumpball", subType=(st or "").lower())
            if (st or "") == "Won" and tno: poss, kind, start, oreb = tno, "start", t or 0.0, False
        elif at == "timeOut":
            ev.update(actionType="timeout", subType=(st or "").lower())
        else:
            ev.update(actionType=str(at).lower(), subType=(st or "").lower())
        ev["s1"], ev["s2"] = str(s1), str(s2)
        pbp.append(ev)
    # box score that does not add up to the final score (the feed sometimes keeps a stale box after overtime):
    # rebuild that team's box from the play-by-play, minutes from the substitutions
    for k in ("1", "2"):
        if sum(int(p.get("sPoints") or 0) for p in T[k]["pl"].values()) == T[k]["score"]:
            continue
        tno = int(k); B = {pn: dict.fromkeys(["pts", "fgm", "fga", "m2", "a2", "m3", "a3", "ftm", "fta", "orb", "drb", "ast", "tov", "stl", "blk", "pf"], 0) for pn in T[k]["pl"]}
        on = {pn for pn, p in T[k]["pl"].items() if p.get("starter")}; since = {pn: 0.0 for pn in on}; secs = {}; last = 0.0
        for e in pbp:
            t = _elapsed(e["period"], e["clock"][:5]) if e.get("clock") else None
            if t is not None: last = max(last, t)
            if e.get("tno") != tno or not e.get("pno"): continue
            b = B.get(str(e["pno"]))
            if b is None: continue
            at = e["actionType"]
            if at in ("2pt", "3pt"):
                b["fga"] += 1; b["a2" if at == "2pt" else "a3"] += 1
                if e["success"]: b["fgm"] += 1; b["m2" if at == "2pt" else "m3"] += 1; b["pts"] += 2 if at == "2pt" else 3
            elif at == "freethrow":
                b["fta"] += 1
                if e["success"]: b["ftm"] += 1; b["pts"] += 1
            elif at == "rebound": b["orb" if e["subType"] == "offensive" else "drb"] += 1
            elif at in ("assist", "turnover", "steal", "block"): b[{"assist": "ast", "turnover": "tov", "steal": "stl", "block": "blk"}[at]] += 1
            elif at == "foul": b["pf"] += 1
            elif at == "substitution" and t is not None:
                pn = str(e["pno"])
                if e["subType"] == "out" and pn in since: secs[pn] = secs.get(pn, 0) + t - since.pop(pn)
                elif e["subType"] == "in": since[pn] = t
        for pn, s0 in since.items(): secs[pn] = secs.get(pn, 0) + last - s0
        for pn, b in B.items():
            p = T[k]["pl"][pn]; sec = int(round(secs.get(pn, 0)))
            p.update(sMinutes=f"{sec // 60}:{sec % 60:02d}", sPoints=b["pts"], sFieldGoalsMade=b["fgm"], sFieldGoalsAttempted=b["fga"],
                     sTwoPointersMade=b["m2"], sTwoPointersAttempted=b["a2"], sThreePointersMade=b["m3"], sThreePointersAttempted=b["a3"],
                     sFreeThrowsMade=b["ftm"], sFreeThrowsAttempted=b["fta"], sReboundsOffensive=b["orb"], sReboundsDefensive=b["drb"],
                     sReboundsTotal=b["orb"] + b["drb"], sAssists=b["ast"], sTurnovers=b["tov"], sSteals=b["stl"], sBlocks=b["blk"], sFoulsPersonal=b["pf"])
        T[k]["box_from_pbp"] = True
    # team totals (from the players, so they always add up)
    for k in ("1", "2"):
        ps = T[k]["pl"].values()
        sm = lambda f: sum(int(p.get(f) or 0) for p in ps)
        T[k].update(tot_sFieldGoalsAttempted=sm("sFieldGoalsAttempted"), tot_sFieldGoalsMade=sm("sFieldGoalsMade"),
                    tot_sFreeThrowsAttempted=sm("sFreeThrowsAttempted"), tot_sTurnovers=sm("sTurnovers"),
                    tot_sReboundsOffensive=sm("sReboundsOffensive"), tot_sReboundsDefensive=sm("sReboundsDefensive"),
                    tot_sThreePointersAttempted=sm("sThreePointersAttempted"))
        for p in ps:  # players only seen in the play-by-play (no box line): fill zeros
            for f in ("sFieldGoalsMade", "sFieldGoalsAttempted", "sTwoPointersMade", "sTwoPointersAttempted", "sThreePointersMade",
                      "sThreePointersAttempted", "sFreeThrowsMade", "sFreeThrowsAttempted", "sReboundsOffensive", "sReboundsDefensive",
                      "sReboundsTotal", "sAssists", "sTurnovers", "sSteals", "sBlocks", "sBlocksReceived", "sFoulsPersonal", "sFoulsOn",
                      "sPlusMinusPoints", "sPointsFastBreak", "sPointsInThePaint", "sPointsSecondChance"):
                p.setdefault(f, 0)
    last_per = max([e["period"] for e in pbp] or [4])
    return dict(tm=T, pbp=pbp, period=last_per, clock="00:00", source="nbl", feed_score=[s1, s2])

def update(L, work, report):
    """Fetch the NBL season(s) in league.json, convert finished games. Returns games list [label, id, date, None, None]."""
    raw = os.path.join(work, "raw"); os.makedirs(raw, exist_ok=True)
    src = os.path.join(work, "src"); os.makedirs(src, exist_ok=True)
    games, skipped = [], []
    for year in L.get("years", []):
        ms = schedule(year, os.path.join(work, f"schedule_{year}.json"))
        if not ms:
            report.setdefault("errors", []).append(f"schedule {year} unavailable"); continue
        keep = [m for m in ms if m.get("phase") == "complete" and m.get("season_type") in L.get("season_types", ["regular"])]
        for m in keep:
            gid = m["id"]; out = os.path.join(raw, f"{gid}.json")
            if not os.path.exists(out):
                s = os.path.join(src, f"{gid}.json")
                if not (os.path.exists(s) or fetch(f"{BASE}/match?match={gid}&league=nbl", s)):
                    skipped.append(m.get("match_title")); continue
                try:
                    d = convert(json.load(open(s)))
                except Exception as ex:
                    skipped.append(f'{m.get("match_title")}: {ex}'); continue
                if len(d["pbp"]) < 200 or not d["tm"]["1"]["pl"]:
                    skipped.append(f'{m.get("match_title")}: no play-by-play'); continue
                json.dump(d, open(out, "w"), separators=(",", ":"))
            rn = "".join(ch for ch in str(m.get("round_label") or "") if ch.isdigit())
            games.append([f"R{rn}" if rn else "R?", gid, local_date(m), None, None])
    games.sort(key=lambda g: (g[2], g[1]))
    per = {}
    for g in games:
        r = g[0]; per[r] = per.get(r, 0) + 1; g[0] = f"{r} G{per[r]}"
    if skipped: report["skipped"] = skipped
    return games

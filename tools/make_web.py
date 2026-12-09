#!/usr/bin/env python3
"""Copy the Agent Hub into the website repo as /agents (Supabase login in front).
python make_web.py SITE_DIR WEB_REPO_DIR"""
import sys, shutil, os
site, web = sys.argv[1], sys.argv[2]
ag = os.path.join(web, "agents"); os.makedirs(ag, exist_ok=True)
s = open(os.path.join(site, "index.html")).read()
head = ('<meta name="robots" content="noindex,nofollow">\n<script src="config.js"></script>\n'
        '<script src="https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2.45.4/dist/umd/supabase.min.js"></script>\n'
        '<script src="auth.js"></script>\n</head>')
s = s.replace("</head>", head, 1).replace("<title>FLB Agent Hub</title>", "<title>Agent Hub · PioneersBasket</title>", 1)
open(os.path.join(ag, "index.html"), "w").write(s)
for f in ("data.json", "history.json", "schedule.json", "impact.json", "leagues.json", "pioneers.png", "league.png"):
    if os.path.exists(os.path.join(site, f)):
        shutil.copy(os.path.join(site, f), os.path.join(ag, f))
# earlier FLB seasons' shot charts (build_shot_history.py, static): agents/shots/<season>.json
if os.path.isdir(os.path.join(site, "shots")):
    shutil.rmtree(os.path.join(ag, "shots"), ignore_errors=True)
    shutil.copytree(os.path.join(site, "shots"), os.path.join(ag, "shots"))
# other leagues (update_leagues.py): agents/leagues/<code>/data.json + impact.json
if os.path.isdir(os.path.join(site, "leagues")):
    shutil.rmtree(os.path.join(ag, "leagues"), ignore_errors=True)
    shutil.copytree(os.path.join(site, "leagues"), os.path.join(ag, "leagues"))
# public share page: same app in read-only mode, one player at a time (pioneersbasket.com/p/#player-id)
pub = os.path.join(web, "p"); os.makedirs(pub, exist_ok=True)
src = open(os.path.join(site, "index.html")).read()
phead = ('<meta name="robots" content="noindex,nofollow">\n<script src="../agents/config.js"></script>\n'
         '<script>window.PB_PUBLIC=true;</script>\n</head>')  # shows saved snapshots only (Supabase pb_get_share), never the data files
open(os.path.join(pub, "index.html"), "w").write(src.replace("</head>", phead, 1).replace("<title>FLB Agent Hub</title>", "<title>Player profile · PioneersBasket</title>", 1))
cfg = os.path.join(ag, "config.js")
if not os.path.exists(cfg):
    open(cfg, "w").write('// Fill in from Supabase: Project Settings > API (the "anon public" key is safe to publish).\n'
                         'window.PB_CONFIG = { supabaseUrl: "", supabaseAnonKey: "" };\n')
# encrypt every data file served under /agents (key pair: tools/hub_public_key.pem here, private key in Supabase)
pem = os.path.join(web, "tools", "hub_public_key.pem")
if os.path.exists(pem):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from encrypt_hub import encrypt_paths
    n = encrypt_paths(pem, [os.path.join(ag, f) for f in ("data.json", "history.json", "schedule.json", "impact.json", "leagues.json", "leagues", "shots")])
    print("encrypted", n, "files")
# home page hero: every made three of the season (and counts), small file
import json
d = json.load(open(os.path.join(site, "data.json")))
played = [l for l in d["lines"] if not l.get("dnp")]
threes = [[s[0], s[1]] for l in played for s in l["sh"] if s[2] == 1 and s[3] == 1]
made = sum(1 for l in played for s in l["sh"] if s[2] == 1)
os.makedirs(os.path.join(web, "assets"), exist_ok=True)
json.dump({"games": len(d["games"]), "made": made, "threes": threes}, open(os.path.join(web, "assets", "hero.json"), "w"), separators=(",", ":"))
print("ok", len(d["games"]), "games", len(threes), "threes")

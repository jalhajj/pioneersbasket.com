# pioneersbasket.com

- `/` home page: work, reels, about, contact (`index.html`, `assets/`)
- `/agents/` the Agent Hub, hidden (not linked anywhere, not indexed), with login, sign-up and approval (`agents/`)
- `supabase/schema.sql` accounts, approval and each agent's saved players
- `tools/` + `.github/workflows/nightly.yml` nightly data update (LeBasket schedule and results, Genius feeds)

## 1. Put it on GitHub
1. github.com > New repository > name it `pioneersbasket.com` > Public > Create.
2. "uploading an existing file" > drag in everything from this folder (including the `.github` folder) > Commit.
3. Settings > Pages > Source: "Deploy from a branch" > Branch `main`, folder `/ (root)` > Save.
4. Settings > Pages > Custom domain: `pioneersbasket.com` > Save.
5. Settings > Actions > General > Workflow permissions: "Read and write permissions" > Save (lets the nightly update publish).

## 2. Point GoDaddy to GitHub
GoDaddy > My Products > pioneersbasket.com > DNS (Manage DNS):
1. Delete the existing `A` record named `@` (GoDaddy's parking page) and any `CNAME` named `www`.
2. Add four `A` records, Name `@`, Value:
   `185.199.108.153`, `185.199.109.153`, `185.199.110.153`, `185.199.111.153`
3. Add one `CNAME`, Name `www`, Value `YOUR-GITHUB-USERNAME.github.io`
4. Wait (10 minutes to a few hours). Then GitHub Settings > Pages > tick "Enforce HTTPS".

## 3. Logins (Supabase, free)
Project "pioneersbasket.com" is already set up: tables, rules and keys are in place (`supabase/schema.sql` is the record).
1. (done) tables and rules
2. (done) `agents/config.js` has the project URL and public key
3. Authentication > URL Configuration: Site URL `https://pioneersbasket.com/agents/`, Redirect URLs add `https://pioneersbasket.com/agents/`.
4. Go to pioneersbasket.com/agents, sign up with your own email, confirm it, then in SQL Editor run:
   `update public.profiles set approved = true, is_admin = true where email = 'YOUR-EMAIL';`
   You now see an "Approvals" tab in the hub to approve or revoke agents.

The season stats files are public (they are public game stats anyway). Each agent's list of players, notes and saved links are private to his account.

## 4. Reels on the home page
Edit `assets/reels.json` (YouTube links play on the page, Instagram reels are embedded):
```json
[
  {"title": "Facts & Stats, Round 2", "url": "https://www.instagram.com/reel/XXXXXXXXXXX/", "note": "The funniest numbers of the round"},
  {"title": "Wael Arakji, every point", "url": "https://www.youtube.com/watch?v=XXXXXXXXXXX"}
]
```
Contact email: set `CONTACT_EMAIL` near the end of `index.html`.

## 5. Nightly update
`.github/workflows/nightly.yml` runs every night (and on demand from the Actions tab > Nightly FLB data > Run workflow). It reads LeBasket (plan A; plan B scans Genius), rebuilds `agents/data.json`, `agents/schedule.json` and `assets/hero.json`, and commits them. The run log and `tools/last_report.json` list new games, warnings and players without a local/foreign flag (`tools/player_status.json`).

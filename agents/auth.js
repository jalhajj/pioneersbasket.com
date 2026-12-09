/* PioneersBasket Agent Hub: login, sign-up, approval and per-agent storage (Supabase).
   Needs window.PB_CONFIG = {supabaseUrl, supabaseAnonKey} from config.js and the supabase-js UMD build. */
(function () {
  const cfg = window.PB_CONFIG || {};
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const css = `
  .gate{position:fixed;inset:0;z-index:50;background:#111;color:#f4f2ec;display:grid;place-items:center;padding:24px;overflow:auto;font:16px/1.5 Barlow,system-ui,sans-serif}
  .gate .box{width:min(440px,100%);background:#1b1b1c;border:1px solid #2e2e30;border-radius:18px;padding:28px}
  .gate h1{font:800 40px/1.05 "Barlow Condensed","Arial Narrow",sans-serif;margin:0 0 6px}.gate h1 b{color:#ff5a1f}
  .gate p{color:#bdbab2;margin:0 0 18px}.gate label{display:block;font-size:14px;font-weight:600;margin:12px 0 4px}
  .gate input{width:100%;min-height:46px;border-radius:10px;border:1px solid #3a3a3c;background:#111;color:#fff;padding:8px 12px;font:inherit;font-size:16px}
  .gate input:focus-visible,.gate button:focus-visible{outline:3px solid #ff5a1f;outline-offset:2px}
  .gate .tabs{display:flex;gap:4px;background:#111;border-radius:12px;padding:4px;margin-bottom:14px}
  .gate .tabs button{flex:1;min-height:40px;border:0;border-radius:9px;background:none;color:#bdbab2;font:inherit;font-weight:600;cursor:pointer}
  .gate .tabs button[aria-pressed=true]{background:#2a2a2a;color:#fff;box-shadow:inset 0 -3px 0 #ff5a1f}
  .gate .go{width:100%;min-height:48px;margin-top:18px;border:0;border-radius:10px;background:#ff5a1f;color:#fff;font:inherit;font-weight:700;font-size:17px;cursor:pointer}
  .gate .go:disabled{opacity:.6}.gate .link{background:none;border:0;color:#ff8a5c;font:inherit;font-size:14px;cursor:pointer;padding:8px 0;min-height:36px}
  .gate .msg{margin-top:14px;font-size:14px;padding:10px 12px;border-radius:10px;background:#242426}.gate .msg.err{background:#3a1616;color:#ffb4b4}.gate .msg.ok{background:#12311f;color:#a6f0c2}
  .gate .home{display:block;margin-top:16px;color:#bdbab2;font-size:14px}
  .admt td,.admt th{white-space:normal;text-align:left}`;
  const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);

  let resolveGate, rejectGate;
  window.HUB_GATE = new Promise((res, rej) => { resolveGate = res; rejectGate = rej; });

  const gate = document.createElement("div"); gate.className = "gate"; gate.setAttribute("role", "dialog"); gate.setAttribute("aria-label", "Sign in to the Agent Hub");
  const show = html => { gate.innerHTML = `<div class="box">${html}<a class="home" href="/">← pioneersbasket.com</a></div>`; if (!gate.isConnected) document.body.appendChild(gate); };
  const head = sub => `<h1>Agent <b>Hub</b></h1><p>${sub}</p>`;

  if (!cfg.supabaseUrl || !cfg.supabaseAnonKey || !window.supabase) {
    document.addEventListener("DOMContentLoaded", () => show(head("The Agent Hub is being set up. Please come back soon.")));
    rejectGate(new Error("not configured")); return;
  }
  const sb = window.supabase.createClient(cfg.supabaseUrl, cfg.supabaseAnonKey, { auth: { persistSession: true, detectSessionInUrl: true, flowType: "pkce" } });
  const back = location.origin + location.pathname;
  let mode = "login", busy = false;

  function form(note) {
    const tab = (k, n) => `<button type="button" data-m="${k}" aria-pressed="${mode === k}">${n}</button>`;
    const body = {
      login: `<label for="em">Email</label><input id="em" type="email" autocomplete="email" required>
              <label for="pw">Password</label><input id="pw" type="password" autocomplete="current-password" required>
              <button class="go" type="submit">Log in</button>
              <button class="link" type="button" data-m="forgot">Forgot your password?</button>`,
      signup: `<label for="nm">Full name</label><input id="nm" autocomplete="name" required>
               <label for="ag">Agency (optional)</label><input id="ag" autocomplete="organization">
               <label for="em">Email</label><input id="em" type="email" autocomplete="email" required>
               <label for="pw">Password (8+ characters)</label><input id="pw" type="password" autocomplete="new-password" minlength="8" required>
               <button class="go" type="submit">Create my account</button>`,
      link: `<label for="em">Email</label><input id="em" type="email" autocomplete="email" required>
             <button class="go" type="submit">Email me a sign-in link</button>`,
      forgot: `<label for="em">Email</label><input id="em" type="email" autocomplete="email" required>
               <button class="go" type="submit">Send a reset link</button><button class="link" type="button" data-m="login">Back to log in</button>`,
      reset: `<label for="pw">New password (8+ characters)</label><input id="pw" type="password" autocomplete="new-password" minlength="8" required>
              <button class="go" type="submit">Save my new password</button>`
    }[mode];
    show(head(mode === "signup" ? "Create an account. PioneersBasket approves each agent before the hub opens." : "Stats, lineups and posts for the players you represent.") +
      (mode === "forgot" || mode === "reset" ? "" : `<div class="tabs">${tab("login", "Log in")}${tab("signup", "Sign up")}${tab("link", "Email link")}</div>`) +
      `<form id="af" novalidate>${body}</form>${note ? `<div class="msg ${note[0]}">${esc(note[1])}</div>` : ""}`);
    gate.querySelectorAll("[data-m]").forEach(b => b.addEventListener("click", () => { mode = b.dataset.m; form(); }));
    gate.querySelector("#af").addEventListener("submit", submit);
    gate.querySelector("input")?.focus();
  }

  async function submit(e) {
    e.preventDefault(); if (busy) return;
    const v = id => (gate.querySelector("#" + id)?.value || "").trim();
    const btn = gate.querySelector(".go"); busy = true; btn.disabled = true;
    try {
      if (mode === "login") {
        const { error } = await sb.auth.signInWithPassword({ email: v("em"), password: v("pw") });
        if (error) throw error;
      } else if (mode === "signup") {
        if (!v("nm")) throw new Error("Please enter your name.");
        if (v("pw").length < 8) throw new Error("The password needs at least 8 characters.");
        const { data, error } = await sb.auth.signUp({ email: v("em"), password: v("pw"), options: { emailRedirectTo: back, data: { full_name: v("nm"), agency: v("ag") } } });
        if (error) throw error;
        if (!data.session) { mode = "login"; form(["ok", "Account created. Check your inbox and confirm your email, then log in."]); return; }
      } else if (mode === "link") {
        const { error } = await sb.auth.signInWithOtp({ email: v("em"), options: { emailRedirectTo: back, shouldCreateUser: false } });
        if (error) throw error;
        form(["ok", "Check your inbox: the sign-in link is on its way. No account yet? Use Sign up first."]); return;
      } else if (mode === "forgot") {
        const { error } = await sb.auth.resetPasswordForEmail(v("em"), { redirectTo: back });
        if (error) throw error;
        mode = "login"; form(["ok", "If this email has an account, a reset link is on its way."]); return;
      } else if (mode === "reset") {
        if (v("pw").length < 8) throw new Error("The password needs at least 8 characters.");
        const { error } = await sb.auth.updateUser({ password: v("pw") });
        if (error) throw error;
        mode = "login"; await enter(); return;
      }
    } catch (err) {
      const m = String(err.message || err);
      form(["err", /invalid login/i.test(m) ? "Wrong email or password." : /not confirmed/i.test(m) ? "Please confirm your email first (check your inbox)." : m]);
    } finally { busy = false; }
  }

  let entered = false;
  async function enter() {
    const { data: { session } } = await sb.auth.getSession();
    if (!session) { form(); return; }
    let prof = null;
    for (let i = 0; i < 4 && !prof; i++) {
      const { data } = await sb.from("profiles").select("*").eq("id", session.user.id).maybeSingle();
      prof = data; if (!prof) await new Promise(r => setTimeout(r, 700));
    }
    if (!prof || !prof.approved) {
      show(head(`Thanks${prof?.full_name ? ", " + esc(prof.full_name.split(" ")[0]) : ""}. Your account is waiting for approval by PioneersBasket. You'll be able to log in as soon as it is approved.`) +
        `<button class="go" id="so" type="button">Sign out</button><button class="link" id="rc" type="button">I've been approved, check again</button>`);
      gate.querySelector("#so").onclick = async () => { await sb.auth.signOut(); form(); };
      gate.querySelector("#rc").onclick = enter; return;
    }
    if (entered) return; entered = true;
    const uid = session.user.id;
    window.HUB_BACKEND = {
      load: async () => { const { data } = await sb.from("agent_state").select("state").eq("user_id", uid).maybeSingle(); return data?.state || {}; },
      save: async state => { const { error } = await sb.from("agent_state").upsert({ user_id: uid, state, updated_at: new Date().toISOString() }); if (error) throw error; },
    };
    if (prof.is_admin) window.HUB_ADMIN = adminView;
    // data files are encrypted on the website: the key is only handed to approved agents (Supabase pb_hub_key)
    let keyP = null;
    const b64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
    const hubKey = () => keyP || (keyP = (async () => {
      const { data, error } = await sb.rpc("pb_hub_key");
      if (error || !data) { keyP = null; throw new Error("Your account cannot open the data. Sign in again."); }
      return crypto.subtle.importKey("jwk", data, { name: "RSA-OAEP", hash: "SHA-256" }, false, ["decrypt"]);
    })());
    window.HUB_DECRYPT = async j => {
      const priv = await hubKey();
      const raw = await crypto.subtle.decrypt({ name: "RSA-OAEP" }, priv, b64(j.k));
      const key = await crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["decrypt"]);
      const gz = await crypto.subtle.decrypt({ name: "AES-GCM", iv: b64(j.iv) }, key, b64(j.d));
      return JSON.parse(await new Response(new Blob([gz]).stream().pipeThrough(new DecompressionStream("gzip"))).text());
    };
    // public share links: a frozen copy of one dossier or match report
    window.HUB_SHARE = async (pid, kind, title, html) => {
      const { data, error } = await sb.from("pb_shares").insert({ pid, kind, title: title.slice(0, 200), html }).select("id").single();
      if (error) throw error;
      return data.id;
    };
    gate.remove();
    const who = document.getElementById("who"); if (who) who.textContent = prof.full_name || session.user.email;
    const nav = document.getElementById("nav");
    window.HUB_VIEWS = { account: accountView };
    if (prof.is_admin) window.HUB_VIEWS.admin = adminView;
    if (nav) {
      if (prof.is_admin) { const a = document.createElement("a"); a.href = "#admin"; a.textContent = "Approvals"; nav.appendChild(a); }
      { const a = document.createElement("a"); a.href = "#account"; a.textContent = "My password"; nav.appendChild(a); }
      const b = document.createElement("a"); b.href = "#"; b.textContent = "Sign out"; b.onclick = async ev => { ev.preventDefault(); await sb.auth.signOut(); location.hash = ""; location.reload(); }; nav.appendChild(b);
    }
    resolveGate();
  }

  const genPw = () => { const c = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"; const a = new Uint32Array(10); crypto.getRandomValues(a); return Array.from(a, n => c[n % c.length]).join(""); };
  async function callAdmin(body) {
    const { data, error } = await sb.functions.invoke("admin-users", { body });
    if (error) { let m = error.message; try { const j = await error.context.json(); m = j.error || m; } catch (e) {} throw new Error(m); }
    if (data && data.error) throw new Error(data.error);
    return data;
  }

  async function accountView(app) {
    const { data: { session } } = await sb.auth.getSession();
    app.innerHTML = `<h1>My password</h1><p class="mut" style="margin-top:0">Signed in as ${esc(session?.user?.email || "")}.</p>
      <form id="cpf" class="card" style="max-width:460px;display:grid;gap:8px"><label for="np" style="font-weight:600">New password (8+ characters)</label>
      <input id="np" type="password" autocomplete="new-password" minlength="8" required><label for="np2" style="font-weight:600">Repeat it</label><input id="np2" type="password" autocomplete="new-password" required>
      <button class="btn pri" type="submit">Save my new password</button><p id="cpm" class="note" role="status"></p></form>`;
    app.querySelector("#cpf").addEventListener("submit", async e => { e.preventDefault(); const a = app.querySelector("#np").value, b = app.querySelector("#np2").value, m = app.querySelector("#cpm");
      if (a.length < 8) { m.textContent = "The password needs at least 8 characters."; return; } if (a !== b) { m.textContent = "The two passwords are different."; return; }
      const { error } = await sb.auth.updateUser({ password: a }); m.textContent = error ? error.message : "Saved. Use this password next time you log in."; if (!error) e.target.reset(); });
  }

  async function adminView(app) {
    app.innerHTML = `<h1>Approvals</h1><p class="mut" style="margin-top:0">Agents who signed up. Approve to open the hub for them, revoke to close it. "Set password" gives an agent a new password you can send him on WhatsApp.</p>
      <div class="scroll"><table class="admt"><thead><tr><th>Name</th><th>Agency</th><th>Email</th><th>Signed up</th><th>Status</th><th>Actions</th></tr></thead><tbody id="adb"><tr><td colspan="6" class="mut">Loading…</td></tr></tbody></table></div><div id="adx"></div>`;
    const note = (m, ok) => { const x = document.getElementById("adx"); if (x) x.innerHTML = `<p class="note" style="color:${ok ? "var(--made)" : "#dc2626"}">${esc(m)}</p>`; };
    const draw = async () => {
      const { data, error } = await sb.from("profiles").select("*").order("created_at", { ascending: false });
      const tb = document.getElementById("adb"); if (!tb) return;
      if (error) { tb.innerHTML = `<tr><td colspan="6">${esc(error.message)}</td></tr>`; return; }
      tb.innerHTML = data.map(p => `<tr data-row="${esc(p.id)}"><td><b>${esc(p.full_name || "–")}</b>${p.is_admin ? ' <span class="pill">Admin</span>' : ""}</td><td>${esc(p.agency || "–")}</td><td>${esc(p.email)}</td><td>${esc(String(p.created_at).slice(0, 10))}</td>
        <td>${p.approved ? '<span class="pill L">Approved</span>' : '<span class="pill q">Waiting</span>'}</td>
        <td style="white-space:nowrap">${p.is_admin ? "" : `<button class="btn ${p.approved ? "" : "pri"}" data-ap="${esc(p.id)}" data-v="${p.approved ? 0 : 1}">${p.approved ? "Revoke" : "Approve"}</button> `}
          <button class="btn" data-pw="${esc(p.id)}" data-em="${esc(p.email)}">Set password</button>
          ${p.is_admin ? "" : ` <button class="btn" data-del="${esc(p.id)}" data-em="${esc(p.email)}">Delete</button>`}</td></tr>`).join("") || `<tr><td colspan="6" class="mut">Nobody yet.</td></tr>`;
      tb.querySelectorAll("[data-ap]").forEach(b => b.addEventListener("click", async () => {
        b.disabled = true; const { error } = await sb.from("profiles").update({ approved: b.dataset.v === "1" }).eq("id", b.dataset.ap);
        error ? note(error.message) : note(b.dataset.v === "1" ? "Approved: he can log in now." : "Access revoked.", true); draw(); }));
      tb.querySelectorAll("[data-pw]").forEach(b => b.addEventListener("click", () => {
        const tr = b.closest("tr"); tr.nextElementSibling?.classList.contains("pwrow") && tr.nextElementSibling.remove();
        const pw = genPw(); const row = document.createElement("tr"); row.className = "pwrow";
        row.innerHTML = `<td colspan="6"><form style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><span>New password for <b>${esc(b.dataset.em)}</b></span>
          <input value="${pw}" aria-label="New password" style="font-family:monospace;min-width:180px"> <button class="btn pri" type="submit">Save</button> <button class="btn" type="button" data-x>Cancel</button></form></td>`;
        tr.after(row); row.querySelector("[data-x]").onclick = () => row.remove();
        row.querySelector("form").addEventListener("submit", async e => { e.preventDefault(); const v = row.querySelector("input").value.trim(); const sbm = row.querySelector("[type=submit]"); sbm.disabled = true;
          try { await callAdmin({ action: "set_password", user_id: b.dataset.pw, password: v });
            row.innerHTML = `<td colspan="6">Saved. Send this to ${esc(b.dataset.em)}: <b style="font-family:monospace">${esc(v)}</b> <button class="btn" type="button" data-c>Copy</button> · he can change it under "My password".</td>`;
            row.querySelector("[data-c]").onclick = async () => { try { await navigator.clipboard.writeText(`Agent Hub: https://pioneersbasket.com/agents/\nEmail: ${b.dataset.em}\nPassword: ${v}`); note("Copied.", true); } catch (err) { note("Copy blocked by the browser."); } };
          } catch (err) { sbm.disabled = false; note(err.message); } }); }));
      tb.querySelectorAll("[data-del]").forEach(b => b.addEventListener("click", () => {
        const tr = b.closest("tr"); if (tr.nextElementSibling?.classList.contains("pwrow")) tr.nextElementSibling.remove();
        const row = document.createElement("tr"); row.className = "pwrow";
        row.innerHTML = `<td colspan="6">Delete <b>${esc(b.dataset.em)}</b> and his saved players for good? <button class="btn pri" data-yes>Yes, delete</button> <button class="btn" data-x>Cancel</button></td>`;
        tr.after(row); row.querySelector("[data-x]").onclick = () => row.remove();
        row.querySelector("[data-yes]").onclick = async () => { try { await callAdmin({ action: "delete_user", user_id: b.dataset.del }); note("Deleted.", true); draw(); } catch (err) { note(err.message); } }; }));
    };
    draw();
  }

  sb.auth.onAuthStateChange((ev) => { if (ev === "PASSWORD_RECOVERY") { mode = "reset"; form(); } else if (ev === "SIGNED_IN" && mode !== "reset") enter(); });
  document.addEventListener("DOMContentLoaded", () => { show(head("Loading…")); enter(); });
})();

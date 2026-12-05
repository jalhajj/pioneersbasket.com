// Admin-only actions for the PioneersBasket Agent Hub (deployed to Supabase as "admin-users").
// The caller must be signed in AND marked is_admin in public.profiles.
import { createClient } from "npm:@supabase/supabase-js@2.45.4";

const ALLOWED = ["https://pioneersbasket.com", "https://www.pioneersbasket.com"];
const cors = (origin: string | null) => ({
  "Access-Control-Allow-Origin": origin && ALLOWED.includes(origin) ? origin : ALLOWED[0],
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
  "Vary": "Origin",
});
const json = (body: unknown, status: number, origin: string | null) =>
  new Response(JSON.stringify(body), { status, headers: { ...cors(origin), "Content-Type": "application/json" } });

Deno.serve(async (req) => {
  const origin = req.headers.get("Origin");
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors(origin) });
  if (req.method !== "POST") return json({ error: "Method not allowed" }, 405, origin);
  const url = Deno.env.get("SUPABASE_URL")!;
  const anon = Deno.env.get("SUPABASE_ANON_KEY")!;
  const service = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
  const authHeader = req.headers.get("Authorization") ?? "";
  const asCaller = createClient(url, anon, { global: { headers: { Authorization: authHeader } } });
  const { data: { user }, error: uerr } = await asCaller.auth.getUser();
  if (uerr || !user) return json({ error: "Not signed in" }, 401, origin);
  const admin = createClient(url, service, { auth: { persistSession: false } });
  const { data: me } = await admin.from("profiles").select("is_admin").eq("id", user.id).maybeSingle();
  if (!me?.is_admin) return json({ error: "Only the admin can do this" }, 403, origin);
  let body: { action?: string; user_id?: string; password?: string };
  try { body = await req.json(); } catch { return json({ error: "Bad request" }, 400, origin); }
  if (body.action === "set_password") {
    const pw = String(body.password ?? "");
    if (!body.user_id || pw.length < 8) return json({ error: "Password needs 8+ characters" }, 400, origin);
    const { error } = await admin.auth.admin.updateUserById(body.user_id, { password: pw });
    if (error) return json({ error: error.message }, 400, origin);
    return json({ ok: true }, 200, origin);
  }
  if (body.action === "delete_user") {
    if (!body.user_id || body.user_id === user.id) return json({ error: "Cannot delete this account" }, 400, origin);
    const { error } = await admin.auth.admin.deleteUser(body.user_id);
    if (error) return json({ error: error.message }, 400, origin);
    return json({ ok: true }, 200, origin);
  }
  return json({ error: "Unknown action" }, 400, origin);
});

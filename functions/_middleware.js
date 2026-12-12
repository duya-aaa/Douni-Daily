const LOGIN = "/_login";
const COOKIE = "__Host-brief";
const LIFETIME = 7 * 24 * 60 * 60;
const encoder = new TextEncoder();

function reply(body, status, headers = {}) {
  return new Response(body, { status, headers: { "Cache-Control": "private, no-store", ...headers } });
}

function login(status = 200) {
  const error = status === 401 ? '<p class="error" role="alert">口令不正确。</p>' : "";
  const css =
    ':root{color-scheme:light dark;--bg:#f6f7f3;--card:#fff;--ink:#1d2c34;--muted:#5d6f78;--line:#dde4e0;--accent:#205c49;--accent-ink:#fff;--err:#c2362b;--err-bg:#fdeceb;--shadow:0 8px 28px rgba(24,42,36,.07)}' +
    '@media(prefers-color-scheme:dark){:root{--bg:#111615;--card:#19211f;--ink:#e7eeeb;--muted:#98aba3;--line:#2c3a35;--accent:#52b788;--accent-ink:#0c1f17;--err:#f47c74;--err-bg:#3b1e1d;--shadow:0 12px 32px rgba(0,0,0,.35)}}' +
    '*{box-sizing:border-box}body{margin:0;min-height:100dvh;display:grid;place-items:center;padding:20px;background:var(--bg);color:var(--ink);font:15px/1.6 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif}' +
    '.card{width:min(400px,100%);background:var(--card);border:1px solid var(--line);border-radius:18px;padding:30px 28px;box-shadow:var(--shadow)}' +
    '.brand{display:flex;align-items:center;gap:10px;margin-bottom:16px}.mark{width:36px;height:36px;border-radius:10px;background:var(--accent);color:var(--accent-ink);display:grid;place-items:center;font-weight:700}' +
    'h1{margin:0;font-size:1.25rem;line-height:1.2}.sub{margin:4px 0 18px;color:var(--muted);font-size:.86rem}' +
    '.error{margin:0 0 14px;padding:9px 12px;border-radius:10px;background:var(--err-bg);color:var(--err);font-size:.86rem}' +
    'label{display:block;font-size:.82rem;font-weight:600;color:var(--muted);margin-bottom:6px}' +
    'input{width:100%;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--ink);font:inherit;font-size:16px}' +
    'button{width:100%;margin-top:14px;padding:10px 16px;border:0;border-radius:10px;background:var(--accent);color:var(--accent-ink);font:inherit;font-weight:600;cursor:pointer}' +
    'button:hover{opacity:.92}';
  return reply(
    '<!doctype html><html lang="zh-CN"><meta charset="utf-8">' +
    '<meta name="viewport" content="width=device-width,initial-scale=1">' +
    '<meta name="color-scheme" content="light dark">' +
    '<title>行业早报登录</title><style>' + css + '</style><body><main class="card">' +
    '<div class="brand"><span class="mark" aria-hidden="true">早</span><h1>行业早报</h1></div>' +
    '<p class="sub">输入访问口令查看每日简报归档。</p>' + error +
    '<form method="post" action="/_login"><label for="pw">访问口令</label>' +
    '<input id="pw" required name="password" type="password" autocomplete="current-password">' +
    '<button type="submit">进入早报</button></form></main></body></html>',
    status,
    { "Content-Type": "text/html; charset=utf-8" },
  );
}

function key(secret) {
  return crypto.subtle.importKey(
    "raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"],
  );
}

async function passwordMatches(secret, expected, supplied) {
  const hmac = await key(secret);
  const signature = await crypto.subtle.sign("HMAC", hmac, encoder.encode("password:" + expected));
  return crypto.subtle.verify("HMAC", hmac, signature, encoder.encode("password:" + supplied));
}

const now = () => Math.floor(Date.now() / 1000);
const session = (expiry, password) => encoder.encode("session:" + expiry + ":" + password);

async function issue(env) {
  const expiry = now() + LIFETIME;
  const signature = await crypto.subtle.sign(
    "HMAC", await key(env.COOKIE_SECRET), session(expiry, env.SITE_PASSWORD),
  );
  const hex = Array.from(new Uint8Array(signature), byte => byte.toString(16).padStart(2, "0")).join("");
  return COOKIE + "=" + expiry + "." + hex +
    "; Path=/; Max-Age=" + LIFETIME + "; HttpOnly; Secure; SameSite=Lax";
}

async function authorized(request, env) {
  const cookies = (request.headers.get("Cookie") || "").split(";").map(value => value.trim());
  const token = cookies.find(value => value.startsWith(COOKIE + "="))?.slice(COOKIE.length + 1);
  const match = /^(\d{1,12})\.([0-9a-f]{64})$/.exec(token || "");
  if (!match || Number(match[1]) <= now()) return false;
  const bytes = Uint8Array.from(match[2].match(/../g), value => parseInt(value, 16));
  return crypto.subtle.verify(
    "HMAC", await key(env.COOKIE_SECRET), bytes, session(match[1], env.SITE_PASSWORD),
  );
}

export async function onRequest({ request, env, next }) {
  if (!env.SITE_PASSWORD || !env.COOKIE_SECRET) return reply("访问口令尚未配置", 503);
  const path = new URL(request.url).pathname;
  if (path === LOGIN) {
    if (request.method === "GET") return login();
    if (request.method !== "POST") return reply(null, 405, { Allow: "GET, POST" });
    let password;
    try {
      password = (await request.formData()).get("password");
    } catch {
      return login(401);
    }
    if (typeof password !== "string" || !(await passwordMatches(env.COOKIE_SECRET, env.SITE_PASSWORD, password))) {
      return login(401);
    }
    return reply(null, 303, { Location: "/", "Set-Cookie": await issue(env) });
  }
  if (!(await authorized(request, env))) return reply(null, 303, { Location: LOGIN });
  const upstream = await next();
  const headers = new Headers(upstream.headers);
  headers.set("Cache-Control", "private, no-store");
  return new Response(upstream.body, { status: upstream.status, statusText: upstream.statusText, headers });
}

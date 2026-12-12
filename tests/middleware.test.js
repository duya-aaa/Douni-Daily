import assert from "node:assert/strict";
import test from "node:test";
import { onRequest } from "../functions/_middleware.js";

const env = { SITE_PASSWORD: "fixture-password", COOKIE_SECRET: "test-signing-secret" };

function invoke(path, { method = "GET", password, cookie, bindings = env } = {}) {
  return onRequest({
    request: new Request("https://brief.example" + path, {
      method,
      body: password === undefined ? undefined : new URLSearchParams({ password }),
      headers: cookie ? { Cookie: cookie } : undefined,
    }),
    env: bindings,
    next: () => new Response("protected fixture"),
  });
}

async function validCookie() {
  const response = await invoke("/_login", { method: "POST", password: env.SITE_PASSWORD });
  assert.equal(response.status, 303);
  assert.equal(response.headers.get("Location"), "/");
  const cookie = response.headers.get("Set-Cookie");
  for (const attribute of ["HttpOnly", "Secure", "SameSite=Lax", "Path=/", "Max-Age=604800"]) {
    assert.ok(cookie.split("; ").includes(attribute));
  }
  assert.match(cookie, /^__Host-brief=\d+\.[0-9a-f]{64};/);
  return cookie.split(";")[0];
}

test("unauthenticated pages and assets redirect to the password form", async () => {
  for (const path of ["/", "/2026-12-07.html", "/style.css", "/filter.js"]) {
    const response = await invoke(path);
    assert.equal(response.status, 303);
    assert.equal(response.headers.get("Location"), "/_login");
  }
  const loginHtml = await (await invoke("/_login")).text();
  assert.match(loginHtml, /type="password"/);
  assert.match(loginHtml, /prefers-color-scheme:dark/);
});

test("correct password issues a signed cookie that opens the archive", async () => {
  const response = await invoke("/2026-12-07.html", { cookie: await validCookie() });
  assert.equal(response.status, 200);
  assert.equal(await response.text(), "protected fixture");
  assert.equal(response.headers.get("Cache-Control"), "private, no-store");
});

test("wrong password is rejected without a cookie", async () => {
  const response = await invoke("/_login", { method: "POST", password: "wrong" });
  assert.equal(response.status, 401);
  assert.equal(response.headers.get("Set-Cookie"), null);
  assert.match(await response.text(), /口令不正确/);
});

test("tampering, secret rotation and password rotation invalidate the cookie", async () => {
  const cookie = await validCookie();
  const badSignature = cookie.slice(0, -1) + (cookie.endsWith("0") ? "1" : "0");
  const badExpiry = cookie.replace(/=\d+\./, "=999999999999.");
  for (const opts of [{ cookie: badSignature }, { cookie: badExpiry },
    { cookie, bindings: { ...env, COOKIE_SECRET: "different-key" } },
    { cookie, bindings: { ...env, SITE_PASSWORD: "different-password" } }]) {
    assert.equal((await invoke("/", opts)).status, 303);
  }
});

test("missing bindings fail closed", async () => {
  const response = await invoke("/", { bindings: { SITE_PASSWORD: env.SITE_PASSWORD } });
  assert.equal(response.status, 503);
  assert.doesNotMatch(await response.text(), /protected fixture/);
});

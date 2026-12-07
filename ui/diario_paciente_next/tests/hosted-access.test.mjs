import assert from "node:assert/strict";
import test from "node:test";
import { generateKeyPairSync, sign } from "node:crypto";
import { requirePsicologaAuth } from "../app/api/psicologa/_auth.js";
import { checkHostedOrigin, getHostedAccess } from "../app/lib/hostedAccess.js";

const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
const jwk = publicKey.export({ format: "jwk" });
const originalFetch = globalThis.fetch;
const envKeys = ["DIARY_HOSTED_DEMO", "CF_ACCESS_TEAM_DOMAIN", "CF_ACCESS_AUD", "DIARY_HOSTED_ACCESS_USERS"];
const saved = Object.fromEntries(envKeys.map((key) => [key, process.env[key]]));
const b64 = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
function token(email = "psych@example.test", audience = "test-aud") {
  const header = b64({ alg: "RS256", kid: "unit-key", typ: "JWT" });
  const payload = b64({ iss: "https://example.cloudflareaccess.com", aud: [audience], email, exp: Math.floor(Date.now() / 1000) + 300 });
  const data = `${header}.${payload}`;
  return `${data}.${sign("RSA-SHA256", Buffer.from(data), privateKey).toString("base64url")}`;
}
function request(jwt, origin = "https://app.test") {
  return new Request(origin ? `${origin}/api` : "https://app.test/api", {
    headers: { host: "app.test", origin, ...(jwt ? { "cf-access-jwt-assertion": jwt } : {}) },
  });
}

test.before(() => {
  process.env.DIARY_HOSTED_DEMO = "1";
  process.env.CF_ACCESS_TEAM_DOMAIN = "example.cloudflareaccess.com";
  process.env.CF_ACCESS_AUD = "test-aud";
  process.env.DIARY_HOSTED_ACCESS_USERS = JSON.stringify({
    "psych@example.test": { role: "professional", patientIds: ["p-1"] },
    "patient@example.test": { role: "patient", patientIds: ["p-1"] },
  });
  globalThis.fetch = async () => Response.json({ keys: [{ ...jwk, kid: "unit-key", alg: "RS256", use: "sig" }] });
});
test.after(() => {
  globalThis.fetch = originalFetch;
  for (const key of envKeys) saved[key] === undefined ? delete process.env[key] : process.env[key] = saved[key];
});

test("verifies Access identity and enforces professional role and patient assignment", async () => {
  const identity = await getHostedAccess(request(token()));
  assert.equal(identity.email, "psych@example.test");
  assert.equal(await requirePsicologaAuth(request(token()), { patientId: "p-1" }), null);
  assert.equal((await requirePsicologaAuth(request(token()), { patientId: "p-2" })).status, 403);
  assert.equal((await requirePsicologaAuth(request(token("patient@example.test")))).status, 403);
});

test("rejects absent or forged identity and validates same-origin requests", async () => {
  assert.equal((await getHostedAccess(request(null))).status, 401);
  assert.equal((await getHostedAccess(request(`${token().slice(0, -2)}xx`))).status, 403);
  assert.equal(checkHostedOrigin(request(token())), null);
  assert.equal(checkHostedOrigin(request(token(), "https://evil.test" )).status, 403);
});

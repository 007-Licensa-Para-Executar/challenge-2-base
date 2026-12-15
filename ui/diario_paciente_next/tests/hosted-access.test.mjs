import assert from "node:assert/strict";
import test from "node:test";
import { generateKeyPairSync, randomUUID, sign } from "node:crypto";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { GET as listPatients, POST as managePatients } from "../app/api/psicologa/pacientes/route.js";
import { POST as askCopilot } from "../app/api/psicologa/rag/route.js";
import { archiveCopilotAnswer } from "../app/api/psicologa/rag/_history.js";
import { GET as copilotHistory } from "../app/api/psicologa/rag/history/route.js";
import { hostedPatient } from "../app/lib/integrationDemo.js";
import { requirePsicologaAuth } from "../app/api/psicologa/_auth.js";
import { checkHostedOrigin, getHostedAccess } from "../app/lib/hostedAccess.js";
import {
  closeAuthDatabase,
  createHostedPatient,
  getHostedIntegrationPatient,
  getHostedPatientByEmail,
  linkHostedPatientPortalAccess,
  revokeHostedPatientPortalAccess,
} from "../app/api/auth/_database.js";

const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
const jwk = publicKey.export({ format: "jwk" });
const originalFetch = globalThis.fetch;
const envKeys = ["DIARY_HOSTED_DEMO", "CF_ACCESS_TEAM_DOMAIN", "CF_ACCESS_AUD", "DIARY_HOSTED_ACCESS_USERS", "AUTH_DATABASE_PATH"];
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
  process.env.AUTH_DATABASE_PATH = ":memory:";
  process.env.CF_ACCESS_TEAM_DOMAIN = "example.cloudflareaccess.com";
  process.env.CF_ACCESS_AUD = "test-aud";
  process.env.DIARY_HOSTED_ACCESS_USERS = JSON.stringify({
    "psych@example.test": { role: "professional", patientIds: ["patient_ana"] },
    "other-psych@example.test": { role: "professional", patientIds: ["patient_ana"] },
    "patient@example.test": { role: "patient", patientIds: ["patient_ana"] },
  });
  globalThis.fetch = async () => Response.json({ keys: [{ ...jwk, kid: "unit-key", alg: "RS256", use: "sig" }] });
});
test.after(() => {
  globalThis.fetch = originalFetch;
  closeAuthDatabase();
  for (const key of envKeys) saved[key] === undefined ? delete process.env[key] : process.env[key] = saved[key];
});

test("verifies Access identity and enforces professional role and patient assignment", async () => {
  const identity = await getHostedAccess(request(token()));
  assert.equal(identity.email, "psych@example.test");
  assert.equal(await requirePsicologaAuth(request(token()), { patientId: "patient_ana" }), null);
  assert.equal((await requirePsicologaAuth(request(token()), { patientId: "patient_bruno" })).status, 403);
  assert.equal((await requirePsicologaAuth(request(token("patient@example.test")))).status, 403);
});

test("rejects absent or forged identity and validates same-origin requests", async () => {
  assert.equal((await getHostedAccess(request(null))).status, 401);
  const [header, claims, signature] = token().split(".");
  const changed = (signature[0] === "A" ? "B" : "A") + signature.slice(1);
  assert.equal((await getHostedAccess(request(`${header}.${claims}.${changed}`))).status, 403);
  assert.equal(checkHostedOrigin(request(token())), null);
  assert.equal(checkHostedOrigin(request(token(), "https://evil.test" )).status, 403);
});

test("lists only assigned patients and rejects another patient's Copilot query", async () => {
  const listResponse = await listPatients(request(token()));
  assert.equal(listResponse.status, 200);
  assert.deepEqual((await listResponse.json()).patients.map(({ id }) => id), ["patient_ana"]);
  assert.equal((await hostedPatient(request(token("patient@example.test")))).id, "patient_ana");
  assert.equal(await hostedPatient(request(token())), null);

  const query = new Request("https://psych.software/api/psicologa/rag", {
    method: "POST",
    headers: { "cf-access-jwt-assertion": token(), "Content-Type": "application/json" },
    body: JSON.stringify({ patientId: "patient_bruno", question: "Mostre os relatos." }),
  });
  assert.equal((await askCopilot(query)).status, 403);
});

test("archives completed Copilot responses by professional, patient and mode", async () => {
  const query = (email, mode, patientId) => new Request(
    `https://app.test/api/psicologa/rag/history?mode=${mode}&patientId=${patientId}`,
    { headers: { "cf-access-jwt-assertion": token(email) } },
  );
  const result = { status: "ok", answer: "Resposta com evidência", question: "Texto original", evidence: [{ record_id: "record-a" }] };
  const scope = { mode: "extractive", patientId: "patient_ana", days: 30 };
  await archiveCopilotAnswer(request(token()), { ...scope, result });
  await archiveCopilotAnswer(request(token()), { ...scope, result: { ...result, status: "confirmation" } });
  const response = await copilotHistory(query("psych@example.test", "extractive", "patient_ana"));
  const { items } = await response.json();
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.equal(items.length, 1);
  assert.equal(items[0].result.question, undefined);
  assert.deepEqual(items[0].result.evidence, result.evidence);
  assert.equal((await (await copilotHistory(query("other-psych@example.test", "extractive", "patient_ana"))).json()).items.length, 0);
  assert.equal((await (await copilotHistory(query("psych@example.test", "ollama", ""))).json()).items.length, 0);
  assert.equal((await copilotHistory(query("psych@example.test", "extractive", "patient_bruno"))).status, 403);
  assert.equal((await copilotHistory(query("patient@example.test", "extractive", "patient_ana"))).status, 403);
});

test("persists hosted registry records and links or revokes patient portal access", async () => {
  const patientId = "54c998c1-6596-4da1-bf5d-6cf357d88001";
  const patient = createHostedPatient({ id: patientId, name: "Paciente Sintético" }, "psych@example.test");
  assert.equal(patient.id, patientId);
  assert.equal(getHostedIntegrationPatient(patientId).email, "");
  assert.equal(linkHostedPatientPortalAccess(patientId, "new.patient@example.test", "other@example.test"), null);
  assert.equal(linkHostedPatientPortalAccess(patientId, "new.patient@example.test", "psych@example.test").id, patientId);
  assert.equal(getHostedPatientByEmail("NEW.PATIENT@example.test").id, patientId);

  const identity = await getHostedAccess(request(token()));
  assert.ok(identity.patientIds.includes(patientId));
  assert.ok((await (await listPatients(request(token()))).json()).patients.some(({ id }) => id === patientId));
  assert.deepEqual((await getHostedAccess(request(token("new.patient@example.test")))).patientIds, [patientId]);
  assert.equal((await hostedPatient(request(token("new.patient@example.test")))).id, patientId);
  assert.equal(revokeHostedPatientPortalAccess(patientId, "psych@example.test"), true);
  assert.equal(revokeHostedPatientPortalAccess(patientId, "psych@example.test"), false);
  assert.equal(getHostedPatientByEmail("new.patient@example.test"), null);
  assert.equal(await hostedPatient(request(token("new.patient@example.test"))), null);
  const refreshed = await getHostedAccess(request(token()));
  assert.ok(!(refreshed instanceof Response), refreshed instanceof Response ? JSON.stringify(await refreshed.json()) : "");
  assert.ok(refreshed.patientIds.includes(patientId));
});

test("blocks hosted mutations without a same-origin request", async () => {
  const response = await managePatients(new Request("https://app.test/api/psicologa/pacientes", {
    method: "POST",
    headers: { host: "app.test", "cf-access-jwt-assertion": token(), "content-type": "application/json" },
    body: JSON.stringify({ action: "revoke", patientId: "54c998c1-6596-4da1-bf5d-6cf357d88001" }),
  }));
  assert.equal(response.status, 403);
});


test("registers a vault ID, binds a separate portal inbox, and revokes it through the hosted API", async () => {
  const directory = mkdtempSync(join(tmpdir(), "diary-hosted-test-"));
  const privateToken = "fixture-registration-token-for-route-test";
  const originalTokenFile = process.env.DIARY_PRIVACY_TOKEN_FILE;
  const accessFetch = globalThis.fetch;
  const patientId = randomUUID();
  const portalEmail = "separate-patient@example.test";
  const post = (payload, email) => managePatients(new Request("https://app.test/api/psicologa/pacientes", {
    method: "POST",
    headers: {
      host: "app.test", origin: "https://app.test", "cf-access-jwt-assertion": token(email),
      "content-type": "application/json",
    },
    body: JSON.stringify(payload),
  }));

  try {
    process.env.DIARY_PRIVACY_TOKEN_FILE = join(directory, "analysis.token");
    writeFileSync(join(directory, "registration.token"), privateToken, { mode: 0o600 });
    globalThis.fetch = async (url, options) => {
      if (url !== "http://127.0.0.1:8001/v1/identity/patients") return accessFetch(url, options);
      assert.equal(options.headers.Authorization, `Bearer ${privateToken}`);
      const body = JSON.parse(options.body);
      assert.equal(body.display_name, "Caso fictício via API");
      assert.equal(body.synthetic, true);
      assert.match(body.patient_key, /^[0-9a-f-]{36}$/);
      return Response.json({ patient_id: patientId });
    };

    assert.equal((await post({ action: "create", name: "Caso fictício via API" })).status, 422);
    const created = await post({ action: "create", name: "Caso fictício via API", synthetic: true });
    assert.equal(created.status, 201);
    assert.equal((await created.json()).patient.id, patientId);
    assert.equal((await getHostedAccess(request(token(portalEmail)))).status, 403);

    const linked = await post({ action: "link", patientId, email: portalEmail });
    assert.equal(linked.status, 200);
    assert.equal((await linked.json()).cloudflareAccessInviteSent, false);
    assert.equal((await hostedPatient(request(token(portalEmail)))).id, patientId);
    assert.equal((await post({ action: "revoke", patientId }, portalEmail)).status, 403);

    const revoked = await post({ action: "revoke", patientId });
    assert.equal(revoked.status, 200);
    assert.equal((await revoked.json()).portalAccessRevoked, true);
    assert.equal(await hostedPatient(request(token(portalEmail))), null);
    assert.ok((await getHostedAccess(request(token()))).patientIds.includes(patientId));
  } finally {
    globalThis.fetch = accessFetch;
    if (originalTokenFile === undefined) delete process.env.DIARY_PRIVACY_TOKEN_FILE;
    else process.env.DIARY_PRIVACY_TOKEN_FILE = originalTokenFile;
    rmSync(directory, { recursive: true, force: true });
  }
});

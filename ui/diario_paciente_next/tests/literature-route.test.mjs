import assert from "node:assert/strict";
import test from "node:test";
import { POST } from "../app/api/psicologa/literatura/route.js";

function request(body, origin = "http://127.0.0.1:3000") {
  return new Request("http://127.0.0.1:3000/api/psicologa/literatura", {
    method: "POST",
    headers: { host: "127.0.0.1:3000", origin },
    body: JSON.stringify(body),
  });
}

test("a literatura dedicada mantém os limites da demonstração local", async () => {
  const demo = process.env.DIARY_INTEGRATION_DEMO;
  const auth = process.env.REQUIRE_PSICOLOGA_AUTH;
  try {
    delete process.env.REQUIRE_PSICOLOGA_AUTH;
    process.env.DIARY_INTEGRATION_DEMO = "1";
    const foreign = await POST(request({ question: "agentes conversacionais" }, "https://externo.invalid"));
    assert.equal(foreign.status, 403);
    assert.equal(foreign.headers.get("cache-control"), "no-store");

    for (const body of [
      { question: " " },
      { question: "x".repeat(2001) },
      { question: "agentes conversacionais", patientId: "patient_ana" },
      { question: "agentes conversacionais", history: [] },
    ]) {
      assert.equal((await POST(request(body))).status, 400);
    }

    process.env.REQUIRE_PSICOLOGA_AUTH = "true";
    assert.equal((await POST(request({ question: "agentes conversacionais" }))).status, 403);
    delete process.env.REQUIRE_PSICOLOGA_AUTH;

    delete process.env.DIARY_INTEGRATION_DEMO;
    assert.equal((await POST(request({ question: "agentes conversacionais" }))).status, 503);
  } finally {
    if (demo === undefined) delete process.env.DIARY_INTEGRATION_DEMO;
    else process.env.DIARY_INTEGRATION_DEMO = demo;
    if (auth === undefined) delete process.env.REQUIRE_PSICOLOGA_AUTH;
    else process.env.REQUIRE_PSICOLOGA_AUTH = auth;
  }
});

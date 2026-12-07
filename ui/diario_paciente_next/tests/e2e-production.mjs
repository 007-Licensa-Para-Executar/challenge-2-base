import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const appDir = path.resolve(__dirname, "..");
const nextBin = path.join(appDir, "node_modules", "next", "dist", "bin", "next");

function assertProductionBuildPresent() {
  const buildIdPath = path.join(appDir, ".next", "BUILD_ID");
  if (!fs.existsSync(buildIdPath)) {
    throw new Error(
      `Build de produção ausente em ${buildIdPath}. Execute 'npm run build' antes de rodar e2e-production.mjs.`,
    );
  }
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      server.close(() => resolve(addr.port));
    });
  });
}

function startNextServer({ port, dbPath }) {
  const logs = [];
  const child = spawn(
    process.execPath,
    [nextBin, "start", "-p", String(port), "-H", "127.0.0.1"],
    {
      cwd: appDir,
      env: {
        ...process.env,
        NODE_ENV: "production",
        PORT: String(port),
        HOSTNAME: "127.0.0.1",
        AUTH_DATABASE_PATH: dbPath,
        ENABLE_OLLAMA_EMOTION: "false",
        REQUIRE_PSICOLOGA_AUTH: "false",
      },
      stdio: ["ignore", "pipe", "pipe"],
      detached: process.platform !== "win32",
    },
  );

  child.stdout?.on("data", (chunk) => logs.push(chunk.toString("utf-8")));
  child.stderr?.on("data", (chunk) => logs.push(chunk.toString("utf-8")));

  return { child, getLogs: () => logs.join("") };
}

async function stopNextServer(server) {
  if (!server?.child || server.child.exitCode !== null) return;
  const pid = server.child.pid;
  const exited = new Promise((resolve) => {
    server.child.once("exit", resolve);
  });

  if (process.platform === "win32" && pid) {
    spawnSync("taskkill", ["/PID", String(pid), "/T", "/F"], { stdio: "ignore" });
  } else if (pid) {
    try {
      process.kill(-pid, "SIGTERM");
    } catch {
      server.child.kill("SIGTERM");
    }
  }

  await Promise.race([
    exited,
    new Promise((resolve) =>
      setTimeout(() => {
        try {
          server.child.kill("SIGKILL");
        } catch {}
        resolve();
      }, 5000),
    ),
  ]);
}

async function waitForHealth(baseUrl, server, warmup = false) {
  const url = `${baseUrl}/api/health${warmup ? "?warmup=1" : ""}`;
  const deadline = Date.now() + 90_000;
  let lastError = null;

  while (Date.now() < deadline) {
    if (server.child.exitCode !== null) {
      throw new Error(
        `next start encerrou prematuramente (código ${server.child.exitCode}):\n${server.getLogs()}`,
      );
    }
    try {
      const res = await fetch(url, { signal: AbortSignal.timeout(60_000) });
      if (res.status === 200) {
        const data = await res.json();
        if (data?.ok === true) return data;
        lastError = `health payload não ok: ${JSON.stringify(data)}`;
      } else {
        lastError = `HTTP ${res.status}`;
      }
    } catch (err) {
      lastError = err.message;
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`Timeout aguardando ${url}: ${lastError}\nLogs:\n${server.getLogs()}`);
}

function assertCleanHtml(html, route) {
  assert.ok(html.length > 200, `HTML vazio ou curto demais em ${route}`);
  assert.ok(!html.includes("Application error: a client-side exception"), `Erro de cliente em ${route}`);
  assert.ok(!html.includes("Application error: a server-side exception"), `Erro de servidor em ${route}`);
  assert.ok(!/<title>500: Internal Server Error<\/title>/i.test(html), `Página 500 em ${route}`);
}

async function runE2E() {
  assertProductionBuildPresent();

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "diario-e2e-prod-"));
  const dbPath = path.join(tmpDir, "e2e-auth.sqlite");
  let server = null;

  try {
    const port1 = await getFreePort();
    const baseUrl1 = `http://127.0.0.1:${port1}`;
    console.log(`[E2E] Iniciando next start (instância 1) em ${baseUrl1} com DB ${dbPath}`);
    server = startNextServer({ port: port1, dbPath });

    const health1 = await waitForHealth(baseUrl1, server, true);
    assert.equal(health1.ok, true);
    assert.equal(health1.db, "ok");
    assert.equal(health1.workerWarm, true);
    console.log("[E2E] /api/health?warmup=1 -> 200 OK:", health1);

    // 1. Verificar rotas de UI públicas e redirecionamento esperado antes do login.
    for (const route of ["/", "/cadastro", "/psicologa", "/psicologa/impactbench"]) {
      const res = await fetch(`${baseUrl1}${route}`);
      assert.equal(res.status, 200, `Esperava HTTP 200 em ${route}, obteve ${res.status}`);
      const html = await res.text();
      assertCleanHtml(html, route);
    }
    const unauthDiarioPage = await fetch(`${baseUrl1}/diario`, { redirect: "follow" });
    assert.equal(unauthDiarioPage.status, 200);
    assertCleanHtml(await unauthDiarioPage.text(), "/diario (unauth redirect)");

    // 2. Cadastro e login sobre HTTP (cookie não deve exigir HTTPS).
    const email = `e2e_${Date.now()}@example.com`;
    const senha = "SenhaSeguraE2E123!";
    const cadastroRes = await fetch(`${baseUrl1}/api/auth/cadastro`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ nome: "Paciente E2E Produção", email, senha }),
    });
    assert.equal(cadastroRes.status, 201, `Cadastro falhou: ${await cadastroRes.clone().text()}`);

    const loginRes = await fetch(`${baseUrl1}/api/auth/login`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email, senha }),
    });
    assert.equal(loginRes.status, 200, `Login falhou: ${await loginRes.clone().text()}`);
    const setCookie = loginRes.headers.get("set-cookie");
    assert.ok(setCookie?.includes("diario_sessao="), "Set-Cookie de sessão ausente no login");
    assert.ok(!/;\s*Secure\b/i.test(setCookie), `Login HTTP não deve marcar Secure: ${setCookie}`);
    const sessionCookie = setCookie.split(";")[0];

    const perfilRes = await fetch(`${baseUrl1}/api/auth/perfil`, {
      headers: { cookie: sessionCookie },
    });
    assert.equal(perfilRes.status, 200);
    const perfilJson = await perfilRes.json();
    const patientId = perfilJson.profile.id;
    assert.ok(patientId, "patientId ausente em /api/auth/perfil");

    const profileForm = new FormData();
    profileForm.set("name", "Paciente E2E Atualizado");
    profileForm.set("email", email);
    profileForm.set("address", "Rua de validação, 123");
    profileForm.set("age", "32");
    profileForm.set("insurancePlan", "Plano E2E");
    const updateProfileRes = await fetch(`${baseUrl1}/api/auth/perfil`, {
      method: "PATCH",
      headers: { cookie: sessionCookie },
      body: profileForm,
    });
    assert.equal(updateProfileRes.status, 200, `Atualização do perfil falhou: ${await updateProfileRes.clone().text()}`);
    const updatedProfile = (await updateProfileRes.json()).profile;
    assert.equal(updatedProfile.name, "Paciente E2E Atualizado");
    assert.equal(updatedProfile.address, "Rua de validação, 123");
    assert.equal(updatedProfile.age, 32);
    assert.equal(updatedProfile.insurancePlan, "Plano E2E");

    // 3. POST /api/diario curto (< 45s)
    const shortText = "Estou com sobrecarga de prazo no trabalho e muita ansiedade antes da reunião.";
    const shortStart = Date.now();
    const shortRes = await fetch(`${baseUrl1}/api/diario`, {
      method: "POST",
      headers: { "content-type": "application/json", cookie: sessionCookie },
      body: JSON.stringify({ text: shortText, inputType: "text" }),
    });
    const shortMs = Date.now() - shortStart;
    assert.equal(shortRes.status, 200, `POST /api/diario curto falhou: ${await shortRes.clone().text()}`);
    assert.ok(shortMs < 45_000, `POST /api/diario curto excedeu 45s: ${shortMs}ms`);
    const shortBody = await shortRes.json();
    assert.equal(shortBody.ok, true);
    assert.ok(shortBody.entry.primary_emotion);
    assert.ok(shortBody.entry.sub_emotion_name);
    for (const field of ["theme_macro", "theme_scores", "polarity_score", "agent1", "analysis_source"]) {
      assert.equal(Object.hasOwn(shortBody.entry, field), false);
    }
    console.log(`[E2E] POST /api/diario curto concluído em ${shortMs}ms`);

    // 4. POST /api/diario longo (>= 3.500 chars, < 45s)
    const longText = (
      "Nesta semana a pressão por metas, entregas e prazos no trabalho aumentou muito e passei várias noites com insônia e aperto no peito. " +
      "Também tive uma conversa difícil com minha família sobre contas acumuladas e cansaço extremo no dia a dia. "
    ).repeat(17);
    assert.ok(longText.length >= 3500, `Texto longo precisa ter >= 3500 chars, tem ${longText.length}`);

    const longStart = Date.now();
    const longRes = await fetch(`${baseUrl1}/api/diario`, {
      method: "POST",
      headers: { "content-type": "application/json", cookie: sessionCookie },
      body: JSON.stringify({ text: longText, inputType: "text" }),
    });
    const longMs = Date.now() - longStart;
    assert.equal(longRes.status, 200, `POST /api/diario longo falhou: ${await longRes.clone().text()}`);
    assert.ok(longMs < 45_000, `POST /api/diario longo excedeu 45s: ${longMs}ms`);
    const longBody = await longRes.json();
    assert.equal(longBody.ok, true);
    assert.ok(longBody.entry.primary_emotion);
    assert.ok(longBody.entry.sub_emotion_name);
    for (const field of ["theme_macro", "theme_scores", "polarity_score", "agent1", "analysis_source"]) {
      assert.equal(Object.hasOwn(longBody.entry, field), false);
    }
    console.log(`[E2E] POST /api/diario longo (${longText.length} chars) concluído em ${longMs}ms`);

    // 5. GET /api/diario e SSR /diario refletem os 2 relatos salvos.
    const getDiarioRes = await fetch(`${baseUrl1}/api/diario`, {
      headers: { cookie: sessionCookie },
    });
    assert.equal(getDiarioRes.status, 200);
    const getDiarioJson = await getDiarioRes.json();
    assert.equal(getDiarioJson.relatos.length, 2);
    for (const r of getDiarioJson.relatos) {
      assert.equal(typeof r.is_risk_emotion, "boolean");
      for (const field of ["theme_macro", "theme_scores", "polarity_score", "agent1", "analysis_source"]) {
        assert.equal(Object.hasOwn(r, field), false);
      }
    }

    const ssrDiarioRes = await fetch(`${baseUrl1}/diario`, {
      headers: { cookie: sessionCookie },
      redirect: "manual",
    });
    assert.equal(ssrDiarioRes.status, 200, `SSR /diario autenticado retornou ${ssrDiarioRes.status}`);
    const ssrDiarioHtml = await ssrDiarioRes.text();
    assertCleanHtml(ssrDiarioHtml, "/diario (autenticado)");
    assert.ok(ssrDiarioHtml.includes("sobrecarga de prazo"), "SSR /diario deve renderizar o relato salvo");

    // 6. Rotas /api/psicologa/* em produção.
    const psicoListRes = await fetch(`${baseUrl1}/api/psicologa/pacientes`);
    assert.equal(psicoListRes.status, 200);
    const psicoList = await psicoListRes.json();
    const listedPatient = psicoList.patients.find((p) => p.id === patientId);
    assert.ok(listedPatient, "Paciente não listado em /api/psicologa/pacientes");
    assert.equal(listedPatient.entryCount, 2);

    const psicoDetailRes = await fetch(`${baseUrl1}/api/psicologa/paciente/${patientId}`);
    assert.equal(psicoDetailRes.status, 200);
    const psicoDetail = await psicoDetailRes.json();
    assert.equal(psicoDetail.entries.length, 2);
    assert.ok(psicoDetail.wheel.total_subtemas_ativos >= 1);
    assert.ok(psicoDetail.entries.every((entry) => entry.analysis_source?.startsWith("theme_mlp_primary_v1")));

    const firstMacro = psicoDetail.wheel.macrotemas.find((m) => m.subtemas?.length > 0);
    assert.ok(firstMacro, "Roda deve conter ao menos um macro-tema com subtemas");
    const firstSubName = firstMacro.subtemas[0].nome;

    // add_report (mantido) + add_report (removido) + remove_report + annotate_subtopic
    const addRep1 = await fetch(`${baseUrl1}/api/psicologa/paciente/${patientId}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        action: "add_report",
        fileName: "avaliacao-clinica-persistida.pdf",
        fileSize: 4096,
        mimeType: "application/pdf",
        notes: "Persistência E2E",
      }),
    });
    assert.equal(addRep1.status, 201);
    const rep1 = (await addRep1.json()).report;

    const addRep2 = await fetch(`${baseUrl1}/api/psicologa/paciente/${patientId}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        action: "add_report",
        fileName: "avaliacao-temporaria.pdf",
        fileSize: 512,
        mimeType: "application/pdf",
        notes: "Será removida",
      }),
    });
    assert.equal(addRep2.status, 201);
    const rep2 = (await addRep2.json()).report;

    const remRep2 = await fetch(`${baseUrl1}/api/psicologa/paciente/${patientId}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ action: "remove_report", reportId: rep2.id }),
    });
    assert.equal(remRep2.status, 200);

    const annotRes = await fetch(`${baseUrl1}/api/psicologa/paciente/${patientId}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        action: "annotate_subtopic",
        macroTema: firstMacro.macro_tema,
        originalName: firstSubName,
        displayName: `${firstSubName} (validado)`,
        clinicalNote: "Anotação clínica persistida E2E",
      }),
    });
    assert.equal(annotRes.status, 200);

    const psychForm = new FormData();
    psychForm.set("name", "Dra. Marina E2E");
    psychForm.set("age", "38");
    psychForm.set("profession", "Psicóloga Clínica");
    psychForm.set("specialty", "TCC");
    psychForm.set("insurancePlans", "Unimed, SulAmérica");
    psychForm.set("resume", "Currículo E2E");
    psychForm.set("professionalExperiences", "Consultório");
    psychForm.set("experienceYears", "12");
    const psychPatchRes = await fetch(`${baseUrl1}/api/psicologa/perfil`, {
      method: "PATCH",
      body: psychForm,
    });
    assert.equal(psychPatchRes.status, 200);

    const ragRes = await fetch(`${baseUrl1}/api/psicologa/rag`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        patientId,
        question: "O paciente relatou sobrecarga de prazo ou insônia?",
        generationMode: "extractive",
      }),
    });
    assert.equal(ragRes.status, 200);
    const ragJson = await ragRes.json();
    assert.equal(ragJson.status, "ok");
    assert.ok(ragJson.evidence.length >= 1);

    // 7. Reiniciar servidor de produção apontando para o mesmo AUTH_DATABASE_PATH.
    console.log("[E2E] Encerrando instância 1 para testar persistência após reinicialização...");
    await stopNextServer(server);
    server = null;

    const port2 = await getFreePort();
    const baseUrl2 = `http://127.0.0.1:${port2}`;
    console.log(`[E2E] Reiniciando next start (instância 2) em ${baseUrl2} com o mesmo DB ${dbPath}`);
    server = startNextServer({ port: port2, dbPath });

    const health2 = await waitForHealth(baseUrl2, server, false);
    assert.equal(health2.ok, true);

    const persistedDiarioRes = await fetch(`${baseUrl2}/api/diario`, {
      headers: { cookie: sessionCookie },
    });
    assert.equal(persistedDiarioRes.status, 200, "Sessão e relatos devem sobreviver à reinicialização");
    const persistedDiario = await persistedDiarioRes.json();
    assert.equal(persistedDiario.relatos.length, 2);

    const persistedProfileRes = await fetch(`${baseUrl2}/api/auth/perfil`, {
      headers: { cookie: sessionCookie },
    });
    assert.equal(persistedProfileRes.status, 200);
    const persistedProfile = (await persistedProfileRes.json()).profile;
    assert.equal(persistedProfile.name, "Paciente E2E Atualizado");
    assert.equal(persistedProfile.address, "Rua de validação, 123");
    assert.equal(persistedProfile.insurancePlan, "Plano E2E");

    const persistedDetailRes = await fetch(`${baseUrl2}/api/psicologa/paciente/${patientId}`);
    assert.equal(persistedDetailRes.status, 200);
    const persistedDetail = await persistedDetailRes.json();
    assert.equal(persistedDetail.entries.length, 2);
    assert.equal(persistedDetail.reports.length, 1);
    assert.equal(persistedDetail.reports[0].id, rep1.id);
    assert.equal(persistedDetail.reports[0].fileName, "avaliacao-clinica-persistida.pdf");
    assert.equal(persistedDetail.annotations.length, 1);
    assert.equal(persistedDetail.annotations[0].display_name, `${firstSubName} (validado)`);

    const persistedPsychRes = await fetch(`${baseUrl2}/api/psicologa/perfil`);
    assert.equal(persistedPsychRes.status, 200);
    const persistedPsych = await persistedPsychRes.json();
    assert.equal(persistedPsych.profile.name, "Dra. Marina E2E");
    assert.equal(persistedPsych.profile.specialty, "TCC");

    console.log("[E2E] SUCESSO: Todos os fluxos de produção e persistência após reinício passaram.");
  } finally {
    await stopNextServer(server);
    try {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    } catch {}
  }
}

runE2E().catch((err) => {
  console.error("[E2E] FALHA:", err);
  process.exit(1);
});

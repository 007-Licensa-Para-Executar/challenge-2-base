import { integrationEnabled, localDemo, patientAlias } from "../../../lib/integrationDemo.js";
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import { obterPacienteLogado } from "../../auth/_backend.js";
import { runPythonOneShot } from "../../../lib/pythonRuntime.js";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const MAX_AUDIO_BYTES = 25 * 1024 * 1024;
const MIME_EXTENSIONS = {
  "audio/webm": ".webm",
  "audio/ogg": ".ogg",
  "audio/mp4": ".mp4",
  "audio/mpeg": ".mp3",
  "audio/wav": ".wav",
  "audio/x-wav": ".wav",
  "audio/aac": ".aac",
};
const EXTENSION_MIMES = Object.fromEntries(
  Object.entries(MIME_EXTENSIONS).map(([mime, extension]) => [extension, mime]),
);

async function runTranscriber(audioPath) {
  const { code, stdout, timedOut, error } = await runPythonOneShot(
    "models.audio_transcribe_cli",
    ["--file", audioPath],
    { timeoutMs: 180_000 },
  );

  if (timedOut) return { ok: false, timedOut: true };
  if (error || code !== 0 || !stdout.trim()) {
    console.error("Falha na transcrição local.");
    return { ok: false };
  }

  try {
    const result = JSON.parse(stdout.trim());
    if (result.status === "empty") {
      return { ok: false, empty: true, message: result.message };
    }
    if (result.status !== "ok" || !String(result.text || "").trim()) {
      console.error("Modelo de transcrição indisponível.");
      return { ok: false };
    }
    return { ok: true, result };
  } catch {
    return { ok: false };
  }
}

export async function POST(request) {
  const paciente = await obterPacienteLogado(request);
  if (!paciente) {
    return Response.json(
      { message: "Acesso não autorizado. Faça login para continuar." },
      { status: 401 },
    );
  }


  if (integrationEnabled() && (!localDemo(request) || !patientAlias(paciente.email))) {
    return Response.json({ message: "Conta fora da demonstração local." }, { status: 403, headers: { "Cache-Control": "no-store" } });
  }
  let tempFilePath = null;
  try {
    const contentType = request.headers.get("content-type") || "";
    let audioBuffer;
    let fileName = "gravacao.webm";
    let mimeType = "";

    if (contentType.includes("multipart/form-data")) {
      const formData = await request.formData();
      const file = formData.get("audio") || formData.get("file");
      if (!file || typeof file === "string") {
        return Response.json({ message: "Nenhum arquivo de áudio foi enviado." }, { status: 400 });
      }
      if (file.size > MAX_AUDIO_BYTES) {
        return Response.json({ message: "O arquivo de áudio excede o limite máximo de 25 MB." }, { status: 413 });
      }

      fileName = path.basename(file.name || fileName);
      mimeType = String(file.type || "").split(";")[0].toLowerCase();
      if (!MIME_EXTENSIONS[mimeType]) {
        mimeType = EXTENSION_MIMES[path.extname(fileName).toLowerCase()] || "";
      }
      audioBuffer = Buffer.from(await file.arrayBuffer());
    } else {
      const body = await request.json().catch(() => null);
      if (!body || typeof body !== "object" || Array.isArray(body)) {
        return Response.json({ message: "Corpo JSON inválido." }, { status: 400 });
      }
      const encoded = typeof body.audioBase64 === "string" ? body.audioBase64 : "";
      if (encoded.length > Math.ceil(MAX_AUDIO_BYTES * 1.4)) {
        return Response.json({ message: "O arquivo de áudio excede o limite máximo de 25 MB." }, { status: 413 });
      }
      fileName = path.basename(String(body.fileName || fileName));
      const dataUrl = encoded.match(/^data:(audio\/[\w.+-]+)(?:;[^;,]+)*;base64,/i);
      mimeType = (dataUrl?.[1] || "").toLowerCase();
      if (!MIME_EXTENSIONS[mimeType]) {
        mimeType = EXTENSION_MIMES[path.extname(fileName).toLowerCase()] || "";
      }
      audioBuffer = Buffer.from(encoded.replace(/^data:audio\/[\w.+-]+(?:;[^;,]+)*;base64,/i, ""), "base64");
    }

    if (!mimeType) {
      return Response.json(
        { message: "Formato de áudio não compatível. Grave novamente pelo diário." },
        { status: 415 },
      );
    }
    if (!audioBuffer?.length) {
      return Response.json({ message: "O áudio gravado está vazio." }, { status: 400 });
    }
    if (audioBuffer.length > MAX_AUDIO_BYTES) {
      return Response.json({ message: "O arquivo de áudio excede o limite máximo de 25 MB." }, { status: 413 });
    }

    tempFilePath = path.join(os.tmpdir(), `diary-audio-${randomUUID()}${MIME_EXTENSIONS[mimeType]}`);
    fs.writeFileSync(tempFilePath, audioBuffer, { mode: 0o600 });

    const transcription = await runTranscriber(tempFilePath);
    if (!transcription.ok) {
      return Response.json(
        {
          message: transcription.timedOut
            ? "A transcrição demorou demais. Tente novamente com uma gravação mais curta."
            : transcription.empty
              ? transcription.message
              : "Não foi possível transcrever o áudio. Confira se o modelo local está disponível.",
        },
        { status: transcription.empty ? 422 : 503 },
      );
    }

    return Response.json({
      ok: true,
      text: transcription.result.text.trim(),
      fileName,
      sizeBytes: audioBuffer.length,
      model: transcription.result.model,
    }, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return Response.json(
      { message: "Falha ao processar áudio. Tente gravar novamente." },
      { status: 500 },
    );
  } finally {
    if (tempFilePath) {
      try {
        fs.unlinkSync(tempFilePath);
      } catch {}
    }
  }
}

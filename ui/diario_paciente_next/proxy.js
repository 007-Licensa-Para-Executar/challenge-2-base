import { NextResponse } from "next/server";
import { getHostedAccess } from "./app/lib/hostedAccess.js";

export async function proxy(request) {
  if (process.env.DIARY_HOSTED_DEMO !== "1") {
    return NextResponse.next();
  }

  const { pathname, search } = request.nextUrl;
  const method = request.method;
  // The Azure health probe reports only service state and cannot warm the worker.
  if (pathname === "/api/health" && !search && method === "GET" &&
      request.headers.get("host") === "127.0.0.1:3001") {
    return NextResponse.next();
  }

  const identity = await getHostedAccess(request);
  if (identity instanceof Response) {
    return identity;
  }
  if (!identity) {
    return new NextResponse("Acesso restrito.", { status: 401, headers: { "Cache-Control": "no-store" } });
  }

  const professionalPath = pathname === "/psicologa" || pathname.startsWith("/psicologa/") ||
    pathname === "/api/psicologa" || pathname.startsWith("/api/psicologa/");
  if (professionalPath && identity.role !== "professional") {
    return new NextResponse("Acesso profissional requerido.", { status: 403, headers: { "Cache-Control": "no-store" } });
  }

  if (method !== "GET" && method !== "HEAD" && request.headers.get("origin") !== "https://psych.software") {
    return new NextResponse("Origem não autorizada.", { status: 403, headers: { "Cache-Control": "no-store" } });
  }

  const response = NextResponse.next();
  response.headers.set("Cache-Control", "private, no-store");
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};

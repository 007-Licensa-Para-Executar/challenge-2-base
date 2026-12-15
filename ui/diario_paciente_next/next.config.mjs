/** @type {import('next').NextConfig} */
const nextConfig = {
  poweredByHeader: false,
  serverExternalPackages: ["node:sqlite"],
  // Permite trial paralelo (ex.: porta 3011) sem disputar o lock de `next dev` em `.next`.
  // Padrão permanece `.next` — a app principal não muda.
  distDir: process.env.NEXT_DIST_DIR?.trim() || ".next",
};

export default nextConfig;

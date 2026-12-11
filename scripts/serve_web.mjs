// 本地观测页静态服务 + /api 反代，行为对齐 frontend/nginx.conf：
//   - 服务 frontend/dist（SPA 回退 index.html）
//   - /api/ 转发到控制面（默认 http://127.0.0.1:13300）
// 用法：node scripts/serve_web.mjs [webPort] [apiBase]
import http from "node:http";
import { readFile } from "node:fs/promises";
import { existsSync } from "node:fs";
import { dirname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const ROOT = join(here, "..");
const DIST = join(ROOT, "frontend", "dist");
const PORT = Number(process.env.WEB_PORT || process.argv[2] || 8300);
const API_BASE = process.env.API_BASE || process.argv[3] || "http://127.0.0.1:13300";

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".ico": "image/x-icon",
  ".map": "application/json",
};

function proxyApi(req, res) {
  const target = new URL(req.url, API_BASE);
  const chunks = [];
  req.on("data", (c) => chunks.push(c));
  req.on("end", () => {
    const proxyReq = http.request(
      target,
      { method: req.method, headers: { ...req.headers, host: target.host } },
      (pr) => {
        res.writeHead(pr.statusCode || 502, pr.headers);
        pr.pipe(res);
      }
    );
    proxyReq.on("error", (e) => {
      res.writeHead(502, { "content-type": "application/json" });
      res.end(JSON.stringify({ ok: false, summary: "控制面不可达: " + e.message }));
    });
    if (chunks.length) proxyReq.end(Buffer.concat(chunks));
    else proxyReq.end();
  });
}

async function serveStatic(req, res) {
  let pathname = decodeURIComponent(new URL(req.url, "http://localhost").pathname);
  if (pathname === "/") pathname = "/index.html";
  let filePath = normalize(join(DIST, pathname));
  if (!filePath.startsWith(DIST)) {
    res.writeHead(403); res.end("forbidden"); return;
  }
  if (!existsSync(filePath)) filePath = join(DIST, "index.html"); // SPA 回退
  try {
    const buf = await readFile(filePath);
    const ext = filePath.slice(filePath.lastIndexOf("."));
    res.writeHead(200, { "content-type": MIME[ext] || "application/octet-stream" });
    res.end(buf);
  } catch {
    res.writeHead(404); res.end("not found");
  }
}

const server = http.createServer((req, res) => {
  if (req.url.startsWith("/api/")) return proxyApi(req, res);
  return serveStatic(req, res);
});
server.listen(PORT, "127.0.0.1", () => {
  console.log(`观测页 http://127.0.0.1:${PORT} （静态 ${DIST}，/api -> ${API_BASE}）`);
});

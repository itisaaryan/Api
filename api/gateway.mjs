/**
 * Vercel Serverless API Gateway (`api/gateway.mjs`).
 *
 * Routes `/api/*` requests from a Vercel deployment to your Render Docker backend
 * configured via `BACKEND_URL`.
 */

const ALLOWED_ROUTE_PATTERNS = [
  /^health$/,
  /^info$/,
  /^convert$/,
  /^batch$/,
  /^batch\/[A-Za-z0-9_-]{8,64}$/,
  /^status\/[A-Za-z0-9_-]{8,64}$/,
  /^download\/[A-Za-z0-9_-]{8,64}$/,
  /^files$/,
  /^files\/[A-Za-z0-9_-]{8,64}$/,
  /^jobs$/,
];

const ALLOWED_METHODS = new Set(["GET", "HEAD", "POST", "DELETE"]);

function parseBackendBase(rawUrl) {
  if (!rawUrl || !String(rawUrl).trim()) {
    return null;
  }
  const trimmed = String(rawUrl).trim().replace(/\/+$/, "");
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    return parsed.origin + parsed.pathname.replace(/\/+$/, "");
  } catch {
    return null;
  }
}

function sendJson(res, statusCode, payload, extraHeaders = {}) {
  res.statusCode = statusCode;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  for (const [k, v] of Object.entries(extraHeaders)) {
    res.setHeader(k, v);
  }
  res.end(JSON.stringify(payload));
}

async function readRequestBody(req) {
  const chunks = [];
  for await (const chunk of req) {
    chunks.push(typeof chunk === "string" ? Buffer.from(chunk) : chunk);
  }
  return chunks.length ? Buffer.concat(chunks) : undefined;
}

export function createGatewayHandler(getBackendUrl = () => process.env.BACKEND_URL) {
  return async function handler(req, res) {
    res.setHeader("Access-Control-Allow-Origin", "*");
    res.setHeader("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS");
    res.setHeader("Access-Control-Allow-Headers", "*");

    if (req.method === "OPTIONS") {
      res.statusCode = 204;
      res.end();
      return;
    }

    if (!ALLOWED_METHODS.has(req.method)) {
      sendJson(res, 405, {
        status: "error",
        message: "HTTP method is not allowed for this endpoint.",
        code: "METHOD_NOT_ALLOWED",
      });
      return;
    }

    const requestUrl = new URL(req.url || "/", "http://localhost");
    const rawPath = (requestUrl.searchParams.get("__path") || "").replace(/^\/+|\/+$/g, "");

    if (!ALLOWED_ROUTE_PATTERNS.some((pattern) => pattern.test(rawPath))) {
      sendJson(res, 404, {
        status: "error",
        message: "Requested API endpoint was not found.",
        code: "NOT_FOUND",
      });
      return;
    }

    const backendBase = parseBackendBase(getBackendUrl());
    if (!backendBase) {
      sendJson(res, 503, {
        status: "error",
        message:
          "Vercel API gateway is live, but BACKEND_URL is not configured. Set BACKEND_URL in Vercel Environment Variables to your Render backend URL.",
        code: "BACKEND_NOT_CONFIGURED",
      });
      return;
    }

    const forwardParams = new URLSearchParams(requestUrl.searchParams);
    forwardParams.delete("__path");
    const querySuffix = forwardParams.toString() ? `?${forwardParams.toString()}` : "";
    const targetUrl = `${backendBase}/api/${rawPath}${querySuffix}`;

    if (rawPath.startsWith("download/") && (req.method === "GET" || req.method === "HEAD")) {
      res.statusCode = 307;
      res.setHeader("Location", targetUrl);
      res.setHeader("Cache-Control", "no-store");
      res.end();
      return;
    }

    try {
      const headers = {
        Accept: "application/json",
      };
      if (req.headers["content-type"]) {
        headers["Content-Type"] = String(req.headers["content-type"]);
      }
      if (req.headers["x-api-key"]) {
        headers["X-API-Key"] = String(req.headers["x-api-key"]);
      }
      if (req.headers["authorization"]) {
        headers["Authorization"] = String(req.headers["authorization"]);
      }
      if (req.headers["x-forwarded-for"]) {
        headers["X-Forwarded-For"] = String(req.headers["x-forwarded-for"]);
      }

      const body = req.method === "POST" ? await readRequestBody(req) : undefined;
      const upstream = await fetch(targetUrl, {
        method: req.method,
        headers,
        body,
        signal: AbortSignal.timeout(55_000),
      });

      const bodyBuffer = Buffer.from(await upstream.arrayBuffer());
      res.statusCode = upstream.status;

      const passHeaders = [
        "content-type",
        "x-ratelimit-limit",
        "x-ratelimit-remaining",
        "x-ratelimit-reset",
        "retry-after",
      ];
      for (const h of passHeaders) {
        const val = upstream.headers.get(h);
        if (val !== null) {
          res.setHeader(h, val);
        }
      }
      res.end(bodyBuffer);
    } catch (err) {
      const isTimeout = err && err.name === "TimeoutError";
      sendJson(res, isTimeout ? 504 : 502, {
        status: "error",
        message: isTimeout
          ? "Upstream media conversion backend timed out while processing request."
          : "Unable to reach upstream media conversion backend.",
        code: isTimeout ? "GATEWAY_TIMEOUT" : "UPSTREAM_UNREACHABLE",
      });
    }
  };
}

export default createGatewayHandler();

import assert from "node:assert/strict";
import http from "node:http";
import test from "node:test";
import { createGatewayHandler } from "../api/gateway.mjs";

async function withServer(handler, fn) {
  const server = http.createServer(handler);
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const addr = server.address();
  const baseUrl = `http://127.0.0.1:${addr.port}`;
  try {
    await fn(baseUrl);
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
}

test("gateway returns 503 when BACKEND_URL is missing", async () => {
  const handler = createGatewayHandler(() => "");
  await withServer(handler, async (url) => {
    const res = await fetch(`${url}/api/gateway?__path=health`);
    assert.equal(res.status, 503);
    const body = await res.json();
    assert.equal(body.status, "error");
    assert.equal(body.code, "BACKEND_NOT_CONFIGURED");
  });
});

test("gateway rejects disallowed routes and methods", async () => {
  const handler = createGatewayHandler(() => "http://127.0.0.1:9999");
  await withServer(handler, async (url) => {
    const badPath = await fetch(`${url}/api/gateway?__path=admin/env`);
    assert.equal(badPath.status, 404);
    assert.equal((await badPath.json()).code, "NOT_FOUND");

    const badMethod = await fetch(`${url}/api/gateway?__path=info`, { method: "PUT" });
    assert.equal(badMethod.status, 405);
    assert.equal((await badMethod.json()).code, "METHOD_NOT_ALLOWED");
  });
});

test("gateway forwards POST /api/convert and DELETE /api/files/{id}", async () => {
  const mockBackend = async (req, res) => {
    const chunks = [];
    for await (const c of req) chunks.push(c);
    const parsed = new URL(req.url, "http://127.0.0.1");
    res.setHeader("Content-Type", "application/json");
    res.end(
      JSON.stringify({
        status: "success",
        method: req.method,
        path: parsed.pathname,
        apiKey: req.headers["x-api-key"] || null,
        body: chunks.length ? JSON.parse(Buffer.concat(chunks).toString("utf-8")) : null,
      })
    );
  };

  await withServer(mockBackend, async (backendUrl) => {
    const handler = createGatewayHandler(() => backendUrl);
    await withServer(handler, async (gwUrl) => {
      const postRes = await fetch(`${gwUrl}/api/gateway?__path=convert`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-API-Key": "k123" },
        body: JSON.stringify({ url: "jNQXAC9IVRw", quality: 320 }),
      });
      assert.equal(postRes.status, 200);
      const postData = await postRes.json();
      assert.equal(postData.method, "POST");
      assert.equal(postData.path, "/api/convert");
      assert.equal(postData.apiKey, "k123");
      assert.equal(postData.body.url, "jNQXAC9IVRw");

      const delRes = await fetch(`${gwUrl}/api/gateway?__path=files/JobId1234`, {
        method: "DELETE",
      });
      assert.equal(delRes.status, 200);
      const delData = await delRes.json();
      assert.equal(delData.method, "DELETE");
      assert.equal(delData.path, "/api/files/JobId1234");
    });
  });
});

test("gateway proxies JSON routes and redirects download route", async () => {
  const mockBackend = (req, res) => {
    const parsed = new URL(req.url, "http://127.0.0.1");
    res.setHeader("Content-Type", "application/json");
    res.setHeader("X-RateLimit-Remaining", "29");
    res.end(
      JSON.stringify({
        status: "success",
        path: parsed.pathname,
        urlParam: parsed.searchParams.get("url"),
      })
    );
  };

  await withServer(mockBackend, async (backendUrl) => {
    const handler = createGatewayHandler(() => backendUrl);
    await withServer(handler, async (gwUrl) => {
      const infoRes = await fetch(
        `${gwUrl}/api/gateway?__path=info&url=https%3A%2F%2Fwww.youtube.com%2Fwatch%3Fv%3DjNQXAC9IVRw`
      );
      assert.equal(infoRes.status, 200);
      assert.equal(infoRes.headers.get("x-ratelimit-remaining"), "29");
      const data = await infoRes.json();
      assert.equal(data.path, "/api/info");
      assert.equal(data.urlParam, "https://www.youtube.com/watch?v=jNQXAC9IVRw");

      const dlRes = await fetch(`${gwUrl}/api/gateway?__path=download/JobId1234`, {
        redirect: "manual",
      });
      assert.equal(dlRes.status, 307);
      assert.equal(dlRes.headers.get("location"), `${backendUrl}/api/download/JobId1234`);
    });
  });
});

test("gateway returns 502 when upstream backend is unreachable", async () => {
  const handler = createGatewayHandler(() => "http://127.0.0.1:1");
  await withServer(handler, async (gwUrl) => {
    const res = await fetch(`${gwUrl}/api/gateway?__path=health`);
    assert.equal(res.status, 502);
    const body = await res.json();
    assert.equal(body.code, "UPSTREAM_UNREACHABLE");
  });
});

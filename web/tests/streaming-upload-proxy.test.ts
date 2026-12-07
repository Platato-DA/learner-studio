// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import test, { type TestContext } from "node:test";
import assert from "node:assert/strict";
import { forwardBackendUpload } from "../lib/streaming-upload-proxy";

type StreamingRequestInit = RequestInit & { duplex: "half" };

function setFrontendEnvironment(t: TestContext, authEnabled: boolean) {
  const previousAuth = process.env.DEEPTUTOR_AUTH_ENABLED;
  const previousPort = process.env.PORT;
  process.env.DEEPTUTOR_AUTH_ENABLED = String(authEnabled);
  process.env.PORT = "47382";
  t.after(() => {
    if (previousAuth === undefined) delete process.env.DEEPTUTOR_AUTH_ENABLED;
    else process.env.DEEPTUTOR_AUTH_ENABLED = previousAuth;
    if (previousPort === undefined) delete process.env.PORT;
    else process.env.PORT = previousPort;
  });
}

test("authenticated remote upload streams the original body and preserves the backend response", async (t) => {
  setFrontendEnvironment(t, true);
  const request = new Request(
    "http://frontend.test/api/knowledge-bases?source=web",
    {
      method: "POST",
      headers: {
        connection: "keep-alive, x-remove-me",
        forwarded: "for=1.2.3.4;host=attacker.example",
        "content-type": "multipart/form-data; boundary=example",
        cookie: "deeptutor_session=token",
        host: "frontend.test",
        "x-forwarded-for": "1.2.3.4",
        "x-forwarded-host": "attacker.example",
        "x-real-ip": "1.2.3.4",
        "x-remove-me": "transport-only",
      },
      body: new Blob(["multipart bytes"]).stream(),
      duplex: "half",
    } as StreamingRequestInit,
  );

  const response = await forwardBackendUpload(request, {
    apiBaseUrl: "http://127.0.0.1:8123",
    fetchImpl: async (input, init) => {
      assert.equal(
        String(input),
        "http://127.0.0.1:8123/api/knowledge-bases?source=web",
      );
      assert.equal(init?.method, "POST");
      const headers = new Headers(init?.headers);
      assert.equal(
        headers.get("content-type"),
        "multipart/form-data; boundary=example",
      );
      assert.equal(headers.get("cookie"), "deeptutor_session=token");
      assert.equal(headers.has("connection"), false);
      assert.equal(headers.has("forwarded"), false);
      assert.equal(headers.has("x-forwarded-for"), false);
      assert.equal(headers.has("x-forwarded-host"), false);
      assert.equal(headers.has("x-real-ip"), false);
      assert.equal(headers.get("x-deeptutor-frontend-host"), "frontend.test");
      assert.equal(headers.has("host"), false);
      assert.equal(headers.has("x-remove-me"), false);
      assert.equal((init as StreamingRequestInit).duplex, "half");
      assert.equal(await new Response(init?.body).text(), "multipart bytes");

      return new Response('{"task_id":"kb_init_1"}', {
        status: 202,
        headers: {
          connection: "close",
          "content-type": "application/json",
          "x-backend": "fastapi",
        },
      });
    },
  });

  assert.equal(response.status, 202);
  assert.equal(response.headers.get("content-type"), "application/json");
  assert.equal(response.headers.get("x-backend"), "fastapi");
  assert.equal(response.headers.has("connection"), false);
  assert.equal(await response.text(), '{"task_id":"kb_init_1"}');
});

test("local upload forwards Origin and drops the client's Expect header", async (t) => {
  setFrontendEnvironment(t, false);
  // A proxy sitting in front of the browser (or curl past 1KB) adds
  // `Expect: 100-continue` once the body is large enough. Node answered it
  // already; replaying it makes undici throw and the forward dies mid-upload.
  const request = new Request(
    "http://localhost:47382/api/knowledge-bases/kb/upload",
    {
      method: "POST",
      headers: {
        host: "localhost:47382",
        origin: "http://localhost:47382",
        "content-type": "multipart/form-data; boundary=example",
        expect: "100-continue",
      },
      body: new Blob(["multipart bytes"]).stream(),
      duplex: "half",
    } as StreamingRequestInit,
  );

  const response = await forwardBackendUpload(request, {
    apiBaseUrl: "http://127.0.0.1:8123",
    fetchImpl: async (_input, init) => {
      const headers = new Headers(init?.headers);
      assert.equal(headers.has("expect"), false);
      assert.equal(headers.get("origin"), "http://localhost:47382");
      assert.equal(headers.get("x-deeptutor-frontend-host"), "localhost:47382");
      return new Response('{"task_id":"kb_upload_1"}', { status: 200 });
    },
  });

  assert.equal(response.status, 200);
});

test("local upload routes reject foreign Host, Origin and Fetch Metadata before forwarding", async (t) => {
  setFrontendEnvironment(t, false);
  const headers: HeadersInit[] = [
    { host: "untrusted.example:47382", "x-forwarded-host": "localhost:47382" },
    { host: "localhost:47382", origin: "https://untrusted.example" },
    { host: "localhost:47382", "sec-fetch-site": "same-site" },
  ];
  for (const requestHeaders of headers) {
    const request = new Request("http://localhost:47382/api/knowledge-bases", {
      method: "POST",
      headers: requestHeaders,
    });
    const response = await forwardBackendUpload(request, {
      fetchImpl: async () => assert.fail("unexpected upload forwarding"),
    });
    assert.equal(response.status, 403);
  }
});

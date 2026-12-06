import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api, appApi, withReference } from "./api";
import { cancelLoggingOut, loginUrl, startLoggingOut } from "./session";

// A fake browser address bar: where the page is, and where it was sent.
const replace = vi.fn();

function respond(status: number, body?: unknown, headers: Record<string, string> = {}) {
  const fetchMock = vi.fn().mockResolvedValue(
    new Response(body === undefined ? null : JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json", ...headers },
    }),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

// Whether a promise settles soon. appApi's promise must never settle on 401.
async function settles(promise: Promise<unknown>): Promise<boolean> {
  const later = new Promise((resolve) => setTimeout(() => resolve("pending"), 20));
  return (await Promise.race([promise.then(() => "settled"), later])) === "settled";
}

beforeEach(() => {
  replace.mockReset();
  vi.stubGlobal("window", {
    location: { pathname: "/classes/c1/attendance", search: "?date=2027-02-10", replace },
  });
});

afterEach(() => {
  cancelLoggingOut();
  vi.unstubAllGlobals();
});

describe("api", () => {
  it("sends JSON to this site's /api/v1 path with the cookie, never cached", async () => {
    const fetchMock = respond(201, { id: "s1" });

    const result = await api<{ id: string }>("/school/students", {
      method: "POST",
      body: { full_name: "Amani" },
    });

    expect(result).toEqual({ ok: true, status: 201, data: { id: "s1" } });
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/school/students", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ full_name: "Amani" }),
      credentials: "same-origin",
      cache: "no-store",
    });
  });

  it("sends GET without a body or content type", async () => {
    const fetchMock = respond(200, {});

    await api("/auth/me");

    expect(fetchMock.mock.calls[0][1]).toMatchObject({
      method: "GET",
      headers: undefined,
      body: undefined,
    });
  });

  it("handles 204 No Content", async () => {
    respond(204);

    expect(await api("/school/x", { method: "DELETE" })).toEqual({
      ok: true,
      status: 204,
      data: null,
    });
  });

  it("returns the API's error, with Retry-After when given", async () => {
    const error = { code: "too_many_requests", message: "Slow down.", request_id: "r1" };
    respond(429, { error }, { "Retry-After": "120" });

    expect(await api("/auth/login", { method: "POST", body: {} })).toEqual({
      ok: false,
      status: 429,
      error,
      retryAfter: 120,
    });
  });

  it("falls back to a general message when the error is not the API's JSON", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>502</html>", { status: 502 })));

    const result = await api("/school/students");

    expect(result).toMatchObject({ ok: false, status: 502, error: { code: "unexpected" } });
  });

  it("reports a network failure as status 0", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));

    const result = await api("/school/students");

    expect(result).toMatchObject({ ok: false, status: 0, error: { code: "network_error" } });
  });

  it("leaves a 401 to the caller (the login page shows it)", async () => {
    respond(401, { error: { code: "invalid_credentials", message: "Invalid email or password." } });

    const result = await api("/auth/login", { method: "POST", body: {} });

    expect(result.status).toBe(401);
    expect(replace).not.toHaveBeenCalled();
  });
});

describe("appApi", () => {
  it("passes every other answer through unchanged", async () => {
    respond(404, { error: { code: "not_found", message: "Not found." } });

    const result = await appApi("/school/classes/c1");

    expect(result).toMatchObject({ ok: false, status: 404 });
    expect(replace).not.toHaveBeenCalled();
  });

  it("sends the person to log in, back to where they are, and never settles", async () => {
    respond(401, { error: { code: "unauthenticated", message: "Log in." } });

    const pending = appApi("/school/classes/c1/attendance/2027-02-10");

    expect(await settles(pending)).toBe(false);
    expect(replace).toHaveBeenCalledWith(
      loginUrl("/classes/c1/attendance?date=2027-02-10"),
    );
    expect(replace.mock.calls[0][0]).toBe(
      "/login?next=%2Fclasses%2Fc1%2Fattendance%3Fdate%3D2027-02-10&expired=1",
    );
  });

  it("uses `next` when the page says where to come back to", async () => {
    const fetchMock = respond(401, {});

    void appApi("/school/assessments/a1/marks", { method: "PUT", body: {}, next: "/classes" });
    await vi.waitFor(() => expect(replace).toHaveBeenCalled());

    expect(replace).toHaveBeenCalledWith(loginUrl("/classes"));
    // `next` is for the page only: it is not sent to the API.
    expect(fetchMock.mock.calls[0][1].body).toBe("{}");
  });

  it("does not leave for the login page while logging out", async () => {
    respond(401, {});
    startLoggingOut();

    const pending = appApi("/school/students");

    expect(await settles(pending)).toBe(false);
    expect(replace).not.toHaveBeenCalled();
  });
});

describe("withReference", () => {
  it("adds the request id people can quote to support", () => {
    expect(withReference({ code: "x", message: "Failed.", request_id: "abc" })).toBe(
      "Failed. (Reference: abc)",
    );
    expect(withReference({ code: "x", message: "Failed." })).toBe("Failed.");
  });
});

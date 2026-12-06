// @vitest-environment happy-dom
import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ApiResult } from "./api";
import { useApi } from "./use-api";

// appApi is replaced by requests the test answers when it chooses, so the
// order in which answers arrive can be controlled.
const pending = new Map<string, ((result: ApiResult<unknown>) => void)[]>();
const requested: string[] = [];

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("./api")>();
  return {
    ...real,
    appApi: (path: string) =>
      new Promise((resolve) => {
        requested.push(path);
        pending.set(path, [...(pending.get(path) ?? []), resolve]);
      }),
  };
});

// Answers the oldest waiting request for `path`, and waits until the hook
// has handled the answer (its .then runs after the promise resolves).
async function answer(path: string, result: ApiResult<unknown>) {
  const waiting = pending.get(path);
  if (!waiting?.length) {
    throw new Error(`No request for ${path} is waiting`);
  }
  const resolve = waiting.shift()!;
  await act(async () => {
    resolve(result);
  });
}

const ok = (data: unknown): ApiResult<unknown> => ({ ok: true, status: 200, data });
const failed = (status: number, message: string): ApiResult<unknown> => ({
  ok: false,
  status,
  error: { code: "x", message, request_id: "req-1" },
  retryAfter: null,
});

beforeEach(() => {
  pending.clear();
  requested.length = 0;
});

describe("useApi", () => {
  it("loads the data", async () => {
    const { result } = renderHook(() => useApi<{ n: number }>("/school/a"));
    expect(result.current).toMatchObject({ data: null, error: null, notFound: null });

    await answer("/school/a", ok({ n: 1 }));

    await waitFor(() => expect(result.current.data).toEqual({ n: 1 }));
    expect(result.current.error).toBeNull();
  });

  it("asks nothing while the path is null", () => {
    renderHook(() => useApi<string>(null));
    expect(requested).toEqual([]);
  });

  it("shows failures with the support reference, or as the page words them", async () => {
    const plain = renderHook(() => useApi("/school/a"));
    await answer("/school/a", failed(500, "Broken."));
    await waitFor(() => expect(plain.result.current.error).toBe("Broken. (Reference: req-1)"));

    const worded = renderHook(() =>
      useApi("/school/b", { describeError: (status, e) => `${status}: ${e.message}` }),
    );
    await answer("/school/b", failed(422, "Bad term."));
    await waitFor(() => expect(worded.result.current.error).toBe("422: Bad term."));
  });

  it("reports 404 as not found only when the page asks", async () => {
    const asks = renderHook(() => useApi("/school/a", { notFound: true }));
    await answer("/school/a", failed(404, "No such class."));
    await waitFor(() => expect(asks.result.current.notFound).toBe("No such class."));
    expect(asks.result.current.error).toBeNull();

    const doesNot = renderHook(() => useApi("/school/b"));
    await answer("/school/b", failed(404, "No such class."));
    await waitFor(() => expect(doesNot.result.current.error).toBe("No such class. (Reference: req-1)"));
    expect(doesNot.result.current.notFound).toBeNull();
  });

  it("keeps the previous data while the next path loads", async () => {
    const { result, rerender } = renderHook(({ path }) => useApi<string>(path), {
      initialProps: { path: "/term/1" },
    });
    await answer("/term/1", ok("term 1"));
    await waitFor(() => expect(result.current.data).toBe("term 1"));

    rerender({ path: "/term/2" });
    expect(result.current.data).toBe("term 1");

    await answer("/term/2", ok("term 2"));
    await waitFor(() => expect(result.current.data).toBe("term 2"));
  });

  it("ignores an answer for a path the page has moved away from", async () => {
    const { result, rerender } = renderHook(({ path }) => useApi<string>(path), {
      initialProps: { path: "/term/1" },
    });
    rerender({ path: "/term/2" });

    await answer("/term/2", ok("term 2"));
    await waitFor(() => expect(result.current.data).toBe("term 2"));
    // The slow answer for term 1 arrives last and must not replace term 2.
    await answer("/term/1", ok("term 1"));

    expect(result.current.data).toBe("term 2");
  });

  it("drops the old data when the next path fails, and the error after a success", async () => {
    const { result, rerender } = renderHook(({ path }) => useApi<string>(path), {
      initialProps: { path: "/term/1" },
    });
    await answer("/term/1", ok("term 1"));
    await waitFor(() => expect(result.current.data).toBe("term 1"));

    rerender({ path: "/term/2" });
    await answer("/term/2", failed(500, "Broken."));
    // Never show term 1's data as if it were term 2's.
    await waitFor(() => expect(result.current.error).toBe("Broken. (Reference: req-1)"));
    expect(result.current.data).toBeNull();

    rerender({ path: "/term/3" });
    await answer("/term/3", ok("term 3"));
    await waitFor(() => expect(result.current.data).toBe("term 3"));
    expect(result.current.error).toBeNull();
  });

  it("asks again on reload, and takes data a save returned", async () => {
    const { result } = renderHook(() => useApi<number>("/school/a"));
    await answer("/school/a", ok(1));
    await waitFor(() => expect(result.current.data).toBe(1));

    act(() => result.current.setData(2));
    expect(result.current.data).toBe(2);

    act(() => result.current.reload());
    expect(requested).toEqual(["/school/a", "/school/a"]);
    await answer("/school/a", ok(3));
    await waitFor(() => expect(result.current.data).toBe(3));
  });

  it("does not ask again when the page passes a new describeError each render", () => {
    const { rerender } = renderHook(() =>
      useApi("/school/a", { describeError: (_status, e) => e.message }),
    );

    rerender();
    rerender();

    expect(requested).toEqual(["/school/a"]);
  });
});

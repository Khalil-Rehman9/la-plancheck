import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiBase, DEFAULT_API_BASE, fetchFeasibility, parseApiError } from "@/lib/api";

describe("apiBase", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("defaults to localhost:8000", () => {
    vi.stubEnv("NEXT_PUBLIC_API_URL", "");
    expect(apiBase()).toBe(DEFAULT_API_BASE);
  });

  it("strips trailing slashes and accepts a relative base", () => {
    vi.stubEnv("NEXT_PUBLIC_API_URL", "https://api.example.com/");
    expect(apiBase()).toBe("https://api.example.com");
    vi.stubEnv("NEXT_PUBLIC_API_URL", "/api/");
    expect(apiBase()).toBe("/api");
  });
});

describe("parseApiError", () => {
  it("reads the contract's {detail: {code, message}} shape", () => {
    const err = parseApiError(404, {
      detail: { code: "parcel_not_found", message: "No parcel at that point" },
    });
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(404);
    expect(err.code).toBe("parcel_not_found");
    expect(err.message).toBe("No parcel at that point");
  });

  it("flattens FastAPI validation errors", () => {
    const err = parseApiError(422, {
      detail: [{ loc: ["body", "address"], msg: "Field required", type: "missing" }],
    });
    expect(err.code).toBe("validation_error");
    expect(err.message).toBe("address: Field required");
  });

  it("falls back to a generic message for unknown bodies", () => {
    expect(parseApiError(500, "boom").code).toBe("http_error");
    expect(parseApiError(502, null).message).toMatch(/502/);
    expect(parseApiError(400, { detail: "bad" }).message).toBe("bad");
  });
});

describe("fetchFeasibility", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it("POSTs to /feasibility and returns the parsed report", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_URL", "http://api.test");
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ report_id: "r1" }), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const report = await fetchFeasibility({ address: "605 S Irving Blvd" });
    expect(report.report_id).toBe("r1");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://api.test/feasibility");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ address: "605 S Irving Blvd" });
  });

  it("throws ApiError with the API's code on 404", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({ detail: { code: "outside_city_of_la", message: "Not in LA" } }),
          { status: 404 },
        ),
      ),
    );
    await expect(fetchFeasibility({ address: "x" })).rejects.toMatchObject({
      name: "ApiError",
      status: 404,
      code: "outside_city_of_la",
      message: "Not in LA",
    });
  });

  it("maps network failures to a network_error ApiError", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("fetch failed");
      }),
    );
    await expect(fetchFeasibility({ apn: "5077-019-003" })).rejects.toMatchObject({
      code: "network_error",
      status: 0,
    });
  });
});

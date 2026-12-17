import { createTtlCache } from "./ttl-cache"

function setup(maxEntries = 10) {
  let t = 1_000
  const clock = {
    now: () => t,
    advance: (ms: number) => {
      t += ms
    },
  }
  const cache = createTtlCache<string | null>({ maxEntries, now: clock.now })
  return { cache, clock }
}

// Found values live 60 s, null (miss) values 10 s.
const ttl = (value: string | null) => (value ? 60_000 : 10_000)

describe("createTtlCache", () => {
  it("serves a hit from memory until its TTL expires", async () => {
    const { cache, clock } = setup()
    const load = vi.fn().mockResolvedValue("tenant-a")

    expect(await cache.get("k", load, ttl)).toBe("tenant-a")
    clock.advance(59_999)
    expect(await cache.get("k", load, ttl)).toBe("tenant-a")
    expect(load).toHaveBeenCalledTimes(1)

    clock.advance(1)
    load.mockResolvedValue("tenant-a2")
    expect(await cache.get("k", load, ttl)).toBe("tenant-a2")
    expect(load).toHaveBeenCalledTimes(2)
  })

  it("expires a miss after its shorter TTL", async () => {
    const { cache, clock } = setup()
    const load = vi.fn().mockResolvedValue(null)

    expect(await cache.get("k", load, ttl)).toBeNull()
    clock.advance(9_999)
    expect(await cache.get("k", load, ttl)).toBeNull()
    expect(load).toHaveBeenCalledTimes(1)

    clock.advance(1)
    load.mockResolvedValue("now-configured")
    expect(await cache.get("k", load, ttl)).toBe("now-configured")
    expect(load).toHaveBeenCalledTimes(2)
  })

  it("does not cache a value whose TTL is zero", async () => {
    const { cache } = setup()
    const load = vi.fn().mockResolvedValue("v")

    await cache.get("k", load, () => 0)
    await cache.get("k", load, () => 0)
    expect(load).toHaveBeenCalledTimes(2)
    expect(cache.size).toBe(0)
  })

  it("shares one in-flight load between concurrent callers", async () => {
    const { cache } = setup()
    let resolve!: (value: string) => void
    const load = vi.fn(
      () =>
        new Promise<string>((r) => {
          resolve = r
        }),
    )

    const first = cache.get("k", load, ttl)
    const second = cache.get("k", load, ttl)
    await Promise.resolve()
    resolve("tenant-a")

    expect(await first).toBe("tenant-a")
    expect(await second).toBe("tenant-a")
    expect(load).toHaveBeenCalledTimes(1)
  })

  it("keeps keys isolated", async () => {
    const { cache } = setup()
    const loadA = vi.fn().mockResolvedValue("tenant-a")
    const loadB = vi.fn().mockResolvedValue("tenant-b")

    const [a, b] = await Promise.all([
      cache.get("domain:a.example.com", loadA, ttl),
      cache.get("domain:b.example.com", loadB, ttl),
    ])
    expect(a).toBe("tenant-a")
    expect(b).toBe("tenant-b")
    expect(await cache.get("domain:a.example.com", loadB, ttl)).toBe("tenant-a")
    expect(loadA).toHaveBeenCalledTimes(1)
    expect(loadB).toHaveBeenCalledTimes(1)
  })

  it("never caches a failed load, but shares it with concurrent callers", async () => {
    const { cache } = setup()
    const load = vi.fn().mockRejectedValue(new Error("backend down"))

    const results = await Promise.allSettled([
      cache.get("k", load, ttl),
      cache.get("k", load, ttl),
    ])
    expect(results.map((r) => r.status)).toEqual(["rejected", "rejected"])
    expect(load).toHaveBeenCalledTimes(1)

    load.mockResolvedValue("recovered")
    expect(await cache.get("k", load, ttl)).toBe("recovered")
    expect(load).toHaveBeenCalledTimes(2)
  })

  it("recovers from a loader that throws synchronously", async () => {
    const { cache } = setup()
    const failing = () => {
      throw new Error("boom")
    }

    await expect(cache.get("k", failing, ttl)).rejects.toThrow("boom")
    expect(await cache.get("k", async () => "ok", ttl)).toBe("ok")
  })

  it("stays within maxEntries, evicting expired then oldest entries", async () => {
    const { cache, clock } = setup(2)

    await cache.get("miss", async () => null, ttl)
    await cache.get("a", async () => "a", ttl)
    clock.advance(10_000) // "miss" has expired, "a" has not
    await cache.get("b", async () => "b", ttl)
    expect(cache.size).toBe(2)

    // Full of live entries: the oldest write ("a") goes.
    await cache.get("c", async () => "c", ttl)
    expect(cache.size).toBe(2)

    const reload = vi.fn().mockResolvedValue("a2")
    expect(await cache.get("a", reload, ttl)).toBe("a2")
    expect(reload).toHaveBeenCalledTimes(1)
    expect(await cache.get("c", reload, ttl)).toBe("c")
  })

  it("rejects a non-positive maxEntries", () => {
    expect(() => createTtlCache({ maxEntries: 0 })).toThrow()
  })
})

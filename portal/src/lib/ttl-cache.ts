/**
 * Small in-memory TTL cache with in-flight deduplication.
 *
 * - Each loaded value is kept for the TTL `ttlFor(value)` returns; a TTL of 0
 *   or less means "do not cache" (the value is still shared with the callers
 *   that were waiting on the same load).
 * - Concurrent `get` calls for the same key share one pending load.
 * - A load that throws is never cached: every waiter gets the error and the
 *   next `get` starts a fresh load.
 * - The cache holds at most `maxEntries` values. When full, expired entries
 *   are dropped first, then the least recently written ones.
 */

export interface TtlCacheOptions {
  maxEntries: number
  /** Clock, injectable for tests. Defaults to `Date.now`. */
  now?: () => number
}

interface Entry<V> {
  value: V
  expiresAt: number
}

export interface TtlCache<V> {
  get(
    key: string,
    load: () => Promise<V>,
    ttlFor: (value: V) => number,
  ): Promise<V>
  delete(key: string): void
  clear(): void
  readonly size: number
}

export function createTtlCache<V>({
  maxEntries,
  now = () => Date.now(),
}: TtlCacheOptions): TtlCache<V> {
  if (!Number.isInteger(maxEntries) || maxEntries < 1) {
    throw new Error("maxEntries must be a positive integer")
  }

  const entries = new Map<string, Entry<V>>()
  const inflight = new Map<string, Promise<V>>()

  function evictIfFull(): void {
    if (entries.size < maxEntries) return
    const t = now()
    for (const [key, entry] of entries) {
      if (entry.expiresAt <= t) entries.delete(key)
    }
    // Map iterates in insertion order, and `store` re-inserts on write, so
    // the first keys are the least recently written.
    for (const key of entries.keys()) {
      if (entries.size < maxEntries) break
      entries.delete(key)
    }
  }

  function store(key: string, value: V, ttlMs: number): void {
    entries.delete(key)
    if (!(ttlMs > 0)) return
    evictIfFull()
    entries.set(key, { value, expiresAt: now() + ttlMs })
  }

  return {
    get(key, load, ttlFor) {
      const hit = entries.get(key)
      if (hit) {
        if (hit.expiresAt > now()) return Promise.resolve(hit.value)
        entries.delete(key)
      }

      const pending = inflight.get(key)
      if (pending) return pending

      // `.then(load)` runs the loader after this frame, so even a loader that
      // throws synchronously settles only after the promise is registered.
      const promise: Promise<V> = Promise.resolve()
        .then(load)
        .then((value) => {
          store(key, value, ttlFor(value))
          return value
        })
        .finally(() => {
          if (inflight.get(key) === promise) inflight.delete(key)
        })
      inflight.set(key, promise)
      return promise
    },
    delete(key) {
      entries.delete(key)
    },
    clear() {
      entries.clear()
      inflight.clear()
    },
    get size() {
      return entries.size
    },
  }
}

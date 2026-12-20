/**
 * Small bounded TTL cache for server-side public reads.
 *
 * The host renders metadata only, so the same public documents are read again
 * and again by different visitors. Caching them in the process removes a remote
 * round trip from most page responses. Entries are bounded and expire, failures
 * are never stored, and nothing private is ever put here: only public event
 * metadata, the public home batch, listing pages and a city's public
 * admin-coverage band.
 */

type Entry<V> = { value: V; expiresAt: number };

export type TtlCache<V> = {
  get(key: string): V | null;
  /**
   * Stores a value. Pass the generation read with `cacheGeneration()` when the
   * read started: a read that began before a cache clear is then not stored.
   */
  set(key: string, value: V, since?: number): void;
  /** Test and diagnostics hook. */
  size(): number;
};

const registry = new Set<Map<string, unknown>>();
const pendingRegistry = new Set<Map<string, unknown>>();
let generation = 0;

/** The current cache generation; it changes on every `clearServerCaches()`. */
export function cacheGeneration(): number {
  return generation;
}

/**
 * Registers a map of reads in flight. A cache clear empties it, so a visitor who
 * arrives after the clear starts a fresh read instead of joining one that began
 * before the change.
 */
export function pendingReads<V>(): Map<string, V> {
  const reads = new Map<string, V>();
  pendingRegistry.add(reads as Map<string, unknown>);
  return reads;
}

/** Removes a finished read, unless a newer read for the same key replaced it. */
export function settleRead<V>(reads: Map<string, V>, key: string, read: V): void {
  if (reads.get(key) === read) reads.delete(key);
}

/**
 * Empties every TTL cache in this process. The Go API calls it (through the
 * host's loopback route) before an edge purge, so a page refilled at the edge
 * right after a change is never rendered from an older in-process copy.
 */
export function clearServerCaches(): number {
  let cleared = 0;
  generation += 1;
  for (const reads of pendingRegistry) reads.clear();
  for (const entries of registry) {
    cleared += entries.size;
    entries.clear();
  }
  return cleared;
}

export function ttlCache<V>(ttlMs: number, maxEntries: number): TtlCache<V> {
  const entries = new Map<string, Entry<V>>();
  registry.add(entries);
  return {
    get(key) {
      const entry = entries.get(key);
      if (!entry) return null;
      if (entry.expiresAt <= Date.now()) {
        entries.delete(key);
        return null;
      }
      // Refresh insertion order so the map stays an LRU queue.
      entries.delete(key);
      entries.set(key, entry);
      return entry.value;
    },
    set(key, value, since) {
      if (since !== undefined && since !== generation) return;
      entries.delete(key);
      entries.set(key, { value, expiresAt: Date.now() + ttlMs });
      while (entries.size > maxEntries) {
        const oldest = entries.keys().next();
        if (oldest.done) break;
        entries.delete(oldest.value);
      }
    },
    size: () => entries.size,
  };
}

/**
 * One public API read and whether its answer may predate the latest change. The
 * Go API sends `no-store` on such an answer (an old copy served while its reload
 * runs). It is used once, for this render: neither this process nor the edge may
 * keep it or a page built from it. A failed read is `{ data: null, outdated: false }`.
 */
export type ApiRead<T> = { data: T | null; outdated: boolean };

export function noRead<T>(): ApiRead<T> {
  return { data: null, outdated: false };
}

/** Whether the API asked that this answer not be stored. */
export function sentNoStore(response: Response): boolean {
  return /no-store/i.test(response.headers.get('Cache-Control') ?? '');
}

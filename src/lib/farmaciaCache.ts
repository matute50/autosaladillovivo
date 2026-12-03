/**
 * Regla de caché de la farmacia de turno.
 *
 * El turno cambia todos los dias a las 08:00, asi que la caché se ancla a ese
 * corte y no a un TTL fijo. Si lo cacheado es de otro dia (o no hay dato), la
 * vida se recorta a la cadencia del cron para no quedar atrapado todo el dia.
 *
 * Funciones puras a proposito: sin `window` ni Supabase, para poder probarse
 * con `node --test` sin dependencias de front.
 */

export const CACHE_KEY = 'saladillovivo_farmacia_turno_cache_v2';
export const SHIFT_HOUR = 8;
export const CACHE_FLOOR_MS = 60_000;
export const RETRY_TTL_MS = 30 * 60_000;
export const CACHE_MAX_TTL_MS = 24 * 60 * 60_000;

export interface FarmaciaCacheEntry {
    data: Record<string, unknown> | null;
    savedAt: number;   // epoch ms
    expiresAt: number; // epoch ms
    dateKey: string;   // 'YYYY-MM-DD' de la fila cacheada; '' si no hay dato
}

// 'YYYY-MM-DD' en hora local del dispositivo (toISOString usa UTC y desfasa el dia).
export function localDateKey(d: Date): string {
    const year = d.getFullYear();
    const month = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${year}-${month}-${day}`;
}

export function rowDateKey(row: { fecha?: string } | null): string {
    if (!row || typeof row.fecha !== 'string') return '';
    return row.fecha.slice(0, 10);
}

export function msUntilNextShiftBoundary(now: Date): number {
    const boundary = new Date(now.getFullYear(), now.getMonth(), now.getDate(), SHIFT_HOUR, 0, 0, 0);
    if (boundary.getTime() <= now.getTime()) {
        boundary.setDate(boundary.getDate() + 1);
    }
    return boundary.getTime() - now.getTime();
}

export function ttlFor(cachedDateKey: string, now: Date): number {
    const boundary = msUntilNextShiftBoundary(now);
    const esDelDia = cachedDateKey !== '' && cachedDateKey === localDateKey(now);
    const raw = esDelDia ? boundary : Math.min(boundary, RETRY_TTL_MS);
    return Math.min(Math.max(raw, CACHE_FLOOR_MS), CACHE_MAX_TTL_MS);
}

export function makeEntry(row: { fecha?: string } | null, now: Date): FarmaciaCacheEntry {
    const savedAt = now.getTime();
    const dateKey = rowDateKey(row);
    return {
        data: row,
        savedAt,
        expiresAt: savedAt + ttlFor(dateKey, now),
        dateKey,
    };
}

// nil si no hay entrada, si el JSON esta corrupto o si tiene la forma vieja (v1).
export function parseEntry(raw: string | null): FarmaciaCacheEntry | null {
    if (!raw) return null;
    try {
        const parsed = JSON.parse(raw) as Partial<FarmaciaCacheEntry> | null;
        if (!parsed || typeof parsed !== 'object') return null;
        if (!Number.isFinite(parsed.savedAt) || !Number.isFinite(parsed.expiresAt)) return null;
        if (typeof parsed.dateKey !== 'string') return null;
        return {
            data: (parsed.data ?? null) as Record<string, unknown> | null,
            savedAt: parsed.savedAt as number,
            expiresAt: parsed.expiresAt as number,
            dateKey: parsed.dateKey,
        };
    } catch {
        return null;
    }
}

export function cacheAction(entry: FarmaciaCacheEntry | null, now: Date): 'use' | 'fetch' {
    if (!entry) return 'fetch';
    const nowMs = now.getTime();
    if (nowMs < entry.savedAt) return 'fetch'; // reloj del dispositivo movido
    if (entry.dateKey === localDateKey(now) && nowMs < entry.expiresAt) return 'use';
    if (nowMs - entry.savedAt < CACHE_FLOOR_MS) return 'use'; // ya consultado hace instantes
    return 'fetch';
}

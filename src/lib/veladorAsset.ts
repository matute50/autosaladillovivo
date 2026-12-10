// Version centralizada del asset animado del velador (public/assets/necrologicas).
//
// Por qué existe: el velador pasó de vela.gif (3.83 MB) a vela.mp4 (93 KB) para
// bajar el peso de la home (docs/perf/2026-12-09-carga-y-ejecucion.md §H1).
// next.config.js sirve todo .mp4 con Cache-Control max-age=31536000, immutable,
// así que el query de versión ES la llave de invalidación: bumpear
// VELADOR_ASSET_VERSION hace que todos los consumidores pasen al binario nuevo
// (misma convención de introAssets.ts).
//
// Sin imports a propósito: lo compila `tsc` suelto en el script
// test:frontend (--outDir scratch/tsc-out), que infiere rootDir de la raíz
// común de los archivos listados. Vive en src/lib/ por eso.
export const VELADOR_ASSET_VERSION = 'v1';

// Vela animada del velador, SIN query (veladorSrc se lo agrega).
export const VELADOR_ASSET_PATH = '/assets/necrologicas/vela.mp4';

export function veladorSrc(): string {
    return `${VELADOR_ASSET_PATH}?v=${VELADOR_ASSET_VERSION}`;
}

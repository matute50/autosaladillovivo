// Version centralizada de los intros locales (public/videos_intro).
//
// Por qué existe: Vercel sirve public/videos_intro con Cache-Control
// max-age=31536000, immutable (spec 2026-12-04 §10). Si los binarios se
// reemplazan y las URLs no cambian, el navegador nunca pide el archivo nuevo
// y el reemplazo no le llega a nadie. introUrl() agrega un query de version
// que ES la llave de invalidación: cambiar INTRO_ASSET_VERSION y todo el
// frontend (store, preload, intro de noticias) pasa a la URL nueva a la vez.
//
// Sin imports a propósito: lo compila `tsc` suelto en el script
// test:frontend (--outDir scratch/tsc-out), que infiere rootDir de la raíz
// común de los archivos listados. Vive en src/lib/ por eso.
export const INTRO_ASSET_VERSION = 'p2a';

// Los 5 intros rotatorios del pre-roll, SIN query (introUrl se lo agrega).
export const INTRO_ASSET_PATHS: readonly string[] = [
    '/videos_intro/intro1.mp4',
    '/videos_intro/intro2.mp4',
    '/videos_intro/intro3.mp4',
    '/videos_intro/intro4.mp4',
    '/videos_intro/intro5.mp4',
];

// Intro de noticias = logo sonoro (noticias.mp4).
export const NEWS_INTRO_PATH = '/videos_intro/noticias.mp4';

export function introUrl(path: string): string {
    return `${path}?v=${INTRO_ASSET_VERSION}`;
}

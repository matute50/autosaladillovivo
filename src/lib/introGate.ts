// Gate de intro en la carga inicial (spec 2026-12-04 §9).
//
// Por qué existe: la intro pesa ~1.7 MB y hoy se dispara apenas carga la
// página, antes de que el usuario haya hecho nada. Si el visitante todavía no
// interactuó, el contenido arranca directo: la intro recién entra desde la
// primera interacción de esa carga de página.
//
// El flag es por carga de página, no se persiste: un reload vuelve a empezar
// sin interacción (lo fija el test 'el estado hasUserInteracted no se persiste').
//
// Sin imports a propósito: lo compila `tsc` suelto en el script test:frontend
// (--outDir scratch/tsc-out), que infiere rootDir de la raíz común de los
// archivos listados. Vive en src/lib/ por eso (misma convención que introAssets.ts).
export interface InitialOverlayState<T> {
    overlayIntroVideo: T | null;
    isPreRollOverlayActive: boolean;
    isContentPlaying: boolean;
}

export function initialOverlay<T>(intro: T | null, hasUserInteracted: boolean): InitialOverlayState<T> {
    // Regla P2: sin interacción previa, el contenido arranca sin branding (spec §9).
    if (!hasUserInteracted) return { overlayIntroVideo: null, isPreRollOverlayActive: false, isContentPlaying: true };
    return { overlayIntroVideo: intro, isPreRollOverlayActive: true, isContentPlaying: false };
}

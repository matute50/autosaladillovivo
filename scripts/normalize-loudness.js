/**
 * NORMALIZACIÓN DE LOUDNESS PARA EL CATÁLOGO DE VIDEOS (tabla 'videos')
 *
 * Calcula el campo 'volumen_extra' que el reproductor (VideoPlayer.tsx)
 * multiplica en el cliente para emparejar la sonoridad de los videos de
 * YouTube contra el nivel del video de referencia de la categoría
 * SEMBRANDO FUTURO.
 *
 * Version 2 (2026-12-08): portada de la notebook Windows a Ubuntu.
 *  - yt-dlp y ffmpeg se resuelven desde PATH (o FFMPEG_BIN/YTDLP_BIN).
 *  - Carga .env.local / .env sin depender del paquete dotenv.
 *  - --missing-only: procesa solo videos sin 'volumen_extra' (modo cron).
 *  - --limit N: subconjunto chico para pruebas.
 *  - --dry-run: mide sin escribir en Supabase.
 *
 * Uso:
 *   node scripts/normalize-loudness.js --missing-only        (mantenimiento semanal)
 *   node scripts/normalize-loudness.js --dry-run --limit 3   (prueba)
 *   node scripts/normalize-loudness.js                       (recalcula todo)
 */

const { createClient } = require('@supabase/supabase-js');
const { execSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const os = require('os');

// ---------- carga de env (sin dotenv) ----------
function loadEnv() {
    for (const file of ['.env.local', '.env']) {
        const p = path.resolve(__dirname, '..', file);
        if (!fs.existsSync(p)) continue;
        for (const line of fs.readFileSync(p, 'utf8').split('\n')) {
            const m = line.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$/i);
            if (m && process.env[m[1]] === undefined) {
                process.env[m[1]] = m[2].replace(/^["']|["']$/g, '');
            }
        }
    }
}
loadEnv();

const supabase = createClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY || process.env.NEXT_PUBLIC_SUPABASE_PUB_KEY
);

// ---------- resolución de binarios (Ubuntu) ----------
function resolveBin(envVar, name) {
    if (process.env[envVar]) return process.env[envVar];
    // ~/.local/bin primero: ahí vive el yt-dlp de pip, siempre actualizado.
    // El de apt queda como fallback (las versiones viejas reciben 403 de googlevideo).
    for (const candidate of [
        `${process.env.HOME || '/home/matias'}/.local/bin/${name}`,
        `/usr/local/bin/${name}`,
        `/usr/bin/${name}`,
    ]) {
        if (fs.existsSync(candidate)) return candidate;
    }
    try {
        return execSync(`which ${name}`, { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim() || null;
    } catch {
        return null;
    }
}

const YTDLP_PATH = resolveBin('YTDLP_BIN', 'yt-dlp');
const FFMPEG_PATH = resolveBin('FFMPEG_BIN', 'ffmpeg');

const REFERENCE_CATEGORY = 'SEMBRANDO FUTURO';
const MULT_CLAMP = [0.2, 5.0]; // margen de seguridad del multiplicador
const SILENT = Symbol('silent'); // marcador de video sin audio medible

// ---------- flags ----------
const args = process.argv.slice(2);
const MISSING_ONLY = args.includes('--missing-only');
const DRY_RUN = args.includes('--dry-run');
const limitFlag = args.findIndex((a) => a === '--limit');
const LIMIT = limitFlag >= 0 ? parseInt(args[limitFlag + 1], 10) : 0;

async function getLoudness(url) {
    // Descarga el mejor audio a un temporal y lo mide con FFmpeg (pass 1 de loudnorm).
    // No se le pasa la URL de googlevideo directo a ffmpeg: responde 403 sin cookies.
    const tmp = path.join(os.tmpdir(), `loudnorm_${Date.now()}_${Math.random().toString(36).slice(2)}`);
    try {
        // Reintento con backoff: YouTube alterna "Sign in to confirm you're not a bot"
        // bajo rate limiting; con esperas largas la mayoría de las extracciones pasa.
        let downloaded = false;
        for (let attempt = 1; attempt <= 3 && !downloaded; attempt++) {
            try {
                execSync(
                    `${YTDLP_PATH} -f bestaudio --no-playlist --socket-timeout 20 --quiet --no-progress ` +
                    `--remote-components ejs:github ` +
                    `-o ${JSON.stringify(tmp)} ${JSON.stringify(url)}`,
                    { timeout: 180000 }
                );
                downloaded = fs.existsSync(tmp) && fs.statSync(tmp).size >= 1000;
            } catch {
                downloaded = false;
            }
            if (!downloaded && attempt < 3) {
                const waitS = 20 * attempt; // 20s, 40s
                console.log(`  [REINTENTO ${attempt}/3] baja de ${waitS}s por bloqueo de YouTube`);
                execSync(`sleep ${waitS}`);
            }
        }
        if (!downloaded) {
            console.error('  [X] No se pudo descargar tras 3 intentos (bloqueo de YouTube)');
            return null;
        }

        const output = execSync(
            `${FFMPEG_PATH} -hide_banner -i ${JSON.stringify(tmp)} -t 30 ` +
            `-af loudnorm=print_format=json -f null - 2>&1`,
            { timeout: 120000, maxBuffer: 8 * 1024 * 1024 }
        ).toString();

        const match = output.match(/\{[\s\S]*\}/);
        if (!match) {
            console.error('  [!] FFmpeg no devolvió JSON de estadísticas');
            return null;
        }
        const stats = JSON.parse(match[0]);
        let loudness = parseFloat(stats.input_i);
        if (!Number.isFinite(loudness)) {
            // -inf: los primeros 30s no tienen sonido. Medir el archivo completo
            // una vez (algunos videos arrancan en silencio o tienen la pista después).
            const outFull = execSync(
                `${FFMPEG_PATH} -hide_banner -i ${JSON.stringify(tmp)} ` +
                `-af loudnorm=print_format=json -f null - 2>&1`,
                { timeout: 300000, maxBuffer: 8 * 1024 * 1024 }
            ).toString();
            const m2 = outFull.match(/\{[\s\S]*\}/);
            loudness = m2 ? parseFloat(JSON.parse(m2[0]).input_i) : NaN;
            if (!Number.isFinite(loudness)) {
                // Video realmente mudo: sin sonoridad medible, multiplicador neutro.
                console.log('  [SILENCIO] sin audio medible → volumen_extra 1.0');
                return SILENT;
            }
        }
        console.log(`  [OK] Nivel: ${loudness.toFixed(2)} LUFS`);
        return loudness;
    } catch (e) {
        console.error(`  [X] Error: ${String(e.message).slice(0, 200)}`);
        return null;
    } finally {
        try { fs.unlinkSync(tmp); } catch { /* nada */ }
    }
}

async function run() {
    if (!YTDLP_PATH || !FFMPEG_PATH) {
        console.error(`Faltan binarios: yt-dlp=${YTDLP_PATH} ffmpeg=${FFMPEG_PATH}`);
        process.exit(1);
    }
    console.log(`Binarios: yt-dlp=${YTDLP_PATH} ffmpeg=${FFMPEG_PATH}`);
    console.log('--- INICIANDO NORMALIZACIÓN DE LOUDNESS ---');

    // Video de referencia: primer video de la categoría sembrando futuro
    const { data: refVideos, error: refErr } = await supabase
        .from('videos')
        .select('url, nombre')
        .eq('categoria', REFERENCE_CATEGORY)
        .not('url', 'is', null)
        .limit(1);
    if (refErr || !refVideos || refVideos.length === 0) {
        console.error(`No se encontró video de referencia en "${REFERENCE_CATEGORY}":`, refErr?.message);
        process.exit(1);
    }

    const refLoudness = await getLoudness(refVideos[0].url);
    if (refLoudness === null) {
        console.error('No se pudo medir el video de referencia.');
        process.exit(1);
    }
    console.log(`REFERENCIA: "${refVideos[0].nombre}" → ${refLoudness.toFixed(2)} LUFS`);

    // Videos a procesar
    let query = supabase
        .from('videos')
        .select('id, url, nombre, categoria, volumen_extra')
        .not('url', 'is', null)
        .neq('categoria', REFERENCE_CATEGORY);
    if (MISSING_ONLY) query = query.is('volumen_extra', null);

    const { data: videos, error } = await query;
    if (error) {
        console.error('Error consultando videos:', error.message);
        process.exit(1);
    }

    let targets = videos || [];
    // Los que ya tienen volumen_extra nulo pero url rota se filtran igual
    if (LIMIT > 0) targets = targets.slice(0, LIMIT);
    console.log(`Videos a procesar: ${targets.length} (missing-only=${MISSING_ONLY}, dry-run=${DRY_RUN})`);

    let ok = 0, fail = 0;
    for (const [i, video] of targets.entries()) {
        console.log(`\n[${i + 1}/${targets.length}] #${video.id} ${video.nombre}`);
        const loudness = await getLoudness(video.url);
        if (loudness === null) { fail++; continue; }

        if (loudness === SILENT) {
            // Sin sonoridad medible: dejar el multiplicador neutro para que
            // los ciclos siguientes no lo vuelvan a descargar.
            if (!DRY_RUN) {
                await supabase.from('videos').update({ volumen_extra: 1.0 }).eq('id', video.id);
            }
            ok++;
            continue;
        }

        const diffDb = refLoudness - loudness;
        const multiplier = Math.pow(10, diffDb / 20);
        const finalMultiplier = Math.min(Math.max(multiplier, MULT_CLAMP[0]), MULT_CLAMP[1]);
        console.log(`  [MULT] ${finalMultiplier.toFixed(3)} (Δ ${diffDb.toFixed(2)} dB)`);

        if (DRY_RUN) { ok++; continue; }
        const { error: updErr } = await supabase
            .from('videos')
            .update({ volumen_extra: finalMultiplier })
            .eq('id', video.id);
        if (updErr) {
            console.error(`  [X] Update falló: ${updErr.message}`);
            fail++;
        } else {
            ok++;
        }
    }

    console.log(`\n--- COMPLETADO: ${ok} ok, ${fail} fallidos ---`);
    // exit 1 solo si nada salió bien (evita alarmar el cron por fallos parciales)
    process.exit(ok === 0 && fail > 0 ? 1 : 0);
}

run();

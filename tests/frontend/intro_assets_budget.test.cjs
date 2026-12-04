const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

// Spec: docs/superpowers/specs/2026-12-04-p2-intros-design.md
// intro5.mp4 pesaba 1765 KB y era el 75% del peso total de la home en produccion.
const DIR = path.join(__dirname, '../../public/videos_intro');
const FILES = ['intro1.mp4','intro2.mp4','intro3.mp4','intro4.mp4','intro5.mp4','noticias.mp4'];
const MAX_BYTES = 600 * 1024;

// Atomos de nivel superior: size(32) + type(4). faststart => moov antes que mdat.
function topLevelAtoms(buf) {
  const out = []; let off = 0;
  while (off + 8 <= buf.length) {
    const size = buf.readUInt32BE(off); const type = buf.toString('ascii', off + 4, off + 8);
    if (size < 8 || off + size > buf.length) break;
    out.push({ type, offset: off }); off += size;
  }
  return out;
}

test('cada intro pesa menos de 600 KB', () => {
  for (const f of FILES) {
    const bytes = fs.statSync(path.join(DIR, f)).size;
    assert.ok(bytes < MAX_BYTES, `${f} pesa ${(bytes / 1024).toFixed(0)} KB (limite 600 KB)`);
  }
});

test('cada intro tiene moov antes que mdat (faststart)', () => {
  for (const f of FILES) {
    const buf = fs.readFileSync(path.join(DIR, f));
    const atoms = topLevelAtoms(buf);
    const moov = atoms.findIndex(a => a.type === 'moov');
    const mdat = atoms.findIndex(a => a.type === 'mdat');
    assert.ok(moov >= 0 && mdat >= 0, `${f}: faltan atomos moov/mdat`);
    assert.ok(moov < mdat, `${f}: moov despues de mdat => el reproductor espera el archivo entero`);
  }
});

test('cada intro es H.264 yuv420p 1280x720 con pista AAC', () => {
  for (const f of FILES) {
    const file = path.join(DIR, f);
    const v = JSON.parse(execFileSync('ffprobe', ['-v','error','-select_streams','v:0',
      '-show_entries','stream=codec_name,pix_fmt,width,height','-of','json', file]).toString());
    const a = JSON.parse(execFileSync('ffprobe', ['-v','error','-select_streams','a:0',
      '-show_entries','stream=codec_name','-of','json', file]).toString());
    assert.equal(v.streams[0].codec_name, 'h264', `${f}: no es H.264`);
    assert.equal(v.streams[0].pix_fmt, 'yuv420p', `${f}: pix_fmt incompatible con TVs`);
    assert.equal(v.streams[0].width, 1280, `${f}: ancho != 1280`);
    assert.equal(v.streams[0].height, 720, `${f}: alto != 720`);
    assert.equal(a.streams[0].codec_name, 'aac', `${f}: sin pista AAC`);
  }
});

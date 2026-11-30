import sharp from 'sharp';
import fs from 'fs';
import path from 'path';

async function processImage(inputPath, outputPath, width, height, quality) {
  try {
    await sharp(inputPath)
      .resize(width, height, { fit: 'inside', withoutEnlargement: true })
      .webp({ quality })
      .toFile(outputPath);
    console.log(`✅ ${path.basename(inputPath)} → ${path.basename(outputPath)} (${width}x${height}, quality ${quality})`);
  } catch (err) {
    console.error(`❌ Error processing ${inputPath}:`, err);
  }
}

const tasks = [
  { input: 'public/maraton.png', output: 'public/maraton.webp', width: 256, height: 256, quality: 85 },
  { input: 'public/qr.png', output: 'public/qr.webp', width: 512, height: 512, quality: 85 },
  { input: 'public/decreto.png', output: 'public/decreto.webp', width: 1000, height: 825, quality: 85 },
  { input: 'public/FONDO_OSCURO.png', output: 'public/FONDO_OSCURO.webp', width: 1000, height: 825, quality: 85 },
  { input: 'public/images/logo-claro.png', output: 'public/images/logo-claro.webp', width: 1024, height: 1024, quality: 85 },
  { input: 'public/images/logo-oscuro.png', output: 'public/images/logo-oscuro.webp', width: 1024, height: 1024, quality: 85 }
];

for (const task of tasks) {
  await processImage(task.input, task.output, task.width, task.height, task.quality);
}

// Delete old PNG files
const pngFilesToDelete = [
  'public/maraton.png',
  'public/qr.png',
  'public/decreto.png',
  'public/FONDO_OSCURO.png',
  'public/images/logo-claro.png',
  'public/images/logo-oscuro.png'
];

for (const file of pngFilesToDelete) {
  try {
    fs.unlinkSync(file);
    console.log(`🗑️  Deleted ${file}`);
  } catch (err) {
    console.error(`⚠️  Could not delete ${file}:`, err);
  }
}

console.log('🚀 All image processing completed.');
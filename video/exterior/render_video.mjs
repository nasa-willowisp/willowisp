// Render out/viewer/mir_fire_flyin.html to PNG frames with headless Chrome, then to MP4 with ffmpeg.
// usage: node exterior/render_video.mjs [fps=30] [WxH=1920x1080] [extra query] [name suffix]
//   e.g. node exterior/render_video.mjs 30 1920x1080 "title=0" _notitle  -> out/mir_fire_flyin_notitle_1920x1080.mp4
// Needs puppeteer-core (npm install, see package.json) and ffmpeg. CHROME overrides the Chrome binary path.
import { createRequire } from 'module';
import { execFileSync } from 'child_process';
import fs from 'fs'; import path from 'path'; import url from 'url';
const VIDEO = path.resolve(path.dirname(url.fileURLToPath(import.meta.url)), '..');
const require = createRequire(path.join(VIDEO, 'package.json'));
const puppeteer = require('puppeteer-core');
const fps = +(process.argv[2] || 30); const [W, H] = (process.argv[3] || '1920x1080').split('x').map(Number);
const extra = process.argv[4] || ''; const suffix = process.argv[5] || '';
const frames = path.join(VIDEO, 'out', 'frames'); fs.rmSync(frames, { recursive: true, force: true }); fs.mkdirSync(frames, { recursive: true });
const browser = await puppeteer.launch({
  executablePath: process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: 'new',
  args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--hide-scrollbars'] });
const page = await browser.newPage(); await page.setViewport({ width: W, height: H, deviceScaleFactor: 1 });
await page.goto(`file://${VIDEO}/out/viewer/mir_fire_flyin.html?dpr=1&clean&${extra}`);
await page.waitForFunction('window.READY === true', { timeout: 120000 });
const dur = await page.evaluate('window.DUR'); const n = Math.round(dur * fps) + 1;
for (let i = 0; i < n; i++) {
  await page.evaluate(t => window.setT(t), i / fps);
  await page.screenshot({ path: path.join(frames, `f${String(i).padStart(4, '0')}.png`) });
  if (i % 60 === 0) console.log(`frame ${i}/${n}`);
}
await browser.close();
const out = path.join(VIDEO, 'out', `mir_fire_flyin${suffix}_${W}x${H}.mp4`);
execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-framerate', String(fps), '-i', path.join(frames, 'f%04d.png'),
  '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18', '-preset', 'slow', '-movflags', '+faststart', out]);
fs.rmSync(frames, { recursive: true, force: true });
console.log('wrote', out);

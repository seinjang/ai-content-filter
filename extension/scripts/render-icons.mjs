/**
 * assets/icon.svg → public/icon/{16,32,48,128}.png (WXT가 manifest 아이콘으로 자동 사용)
 * 실행: CHROME_PATH=/path/to/chrome node scripts/render-icons.mjs
 */
import { mkdir, readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import puppeteer from 'puppeteer-core';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const svg = await readFile(path.join(root, 'assets/icon.svg'), 'utf8');
const outDir = path.join(root, 'public/icon');
await mkdir(outDir, { recursive: true });

const browser = await puppeteer.launch({ executablePath: process.env.CHROME_PATH ?? '/usr/bin/google-chrome', headless: true, pipe: true });
try {
  const page = await browser.newPage();
  for (const size of [16, 32, 48, 128]) {
    await page.setViewport({ width: size, height: size });
    await page.setContent(`<style>html,body{margin:0;background:transparent}svg{display:block;width:${size}px;height:${size}px}</style>${svg}`);
    await page.screenshot({ path: path.join(outDir, `${size}.png`), omitBackground: true });
  }
} finally {
  await browser.close();
}
console.log(`아이콘 생성: ${outDir}`);

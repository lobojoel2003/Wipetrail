// Regenerate the README screenshots from a running demo instance.
//
//   make demo && make run            # in one terminal
//   node scripts/screenshots.mjs http://127.0.0.1:8000 docs/images [fake-camera.y4m]
//
// Needs Playwright with Chromium. With a .y4m video of a serial-number label,
// the scanner screenshot shows a real camera scan (decoded by ZXing).
import { chromium, devices } from "playwright";

const [base = "http://127.0.0.1:8000", out = "docs/images", camera] = process.argv.slice(2);
const args = camera
  ? ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", `--use-file-for-fake-video-capture=${camera}`]
  : [];
const browser = await chromium.launch({ args });

async function login(context) {
  const page = await context.newPage();
  await page.goto(`${base}/accounts/login/`);
  await page.fill("#id_username", "coordinator");
  await page.fill("#id_password", "wipetrail-demo");
  await Promise.all([page.waitForURL(`${base}/`), page.click("button[type=submit]")]);
  return page;
}

const desktop = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
const page = await login(desktop);

async function shot(path, name, { fullPage = false, clipHeight } = {}) {
  await page.goto(base + path);
  await page.waitForLoadState("networkidle");
  const options = { path: `${out}/${name}.png`, fullPage };
  if (clipHeight) options.clip = { x: 0, y: 0, width: 1440, height: clipHeight };
  await page.screenshot(options);
  console.log(`${out}/${name}.png`);
}

await shot("/", "dashboard");
await shot("/batches/WT-2026-0002/", "batch", { fullPage: true, clipHeight: 1180 });

// A device that went all the way: pickup, erasure, grading, handoff, certificate.
await page.goto(`${base}/batches/WT-2026-0001/`);
const href = await page.locator("tr:has(.chip[data-status=handed_off]) a.serial").first().getAttribute("href");
await shot(href, "device", { fullPage: true, clipHeight: 1400 });
await shot("/reports/", "impact", { fullPage: true, clipHeight: 1000 });
await shot("/erasure/inbox/", "erasure-inbox", { clipHeight: 640 });
await shot("/verify/WTC-2026-0001/", "verify");

// The scanner on a phone.
const phone = await browser.newContext({
  ...devices["Pixel 7"],
  storageState: await desktop.storageState(),
  permissions: camera ? ["camera"] : [],
});
const mobile = await phone.newPage();
await mobile.goto(`${base}/scan/?batch=WT-2026-0003`);
await mobile.waitForLoadState("networkidle");
for (const serial of ["PF3MW7RA", "PF3MW7RB"]) {
  await mobile.fill("[data-manual-input]", serial);
  await mobile.press("[data-manual-input]", "Enter");
  await mobile.waitForTimeout(400);
}
if (camera) {
  await mobile.click("[data-start]");
  await mobile.waitForSelector(".scan-list li:has-text('PF2XK9QZ')", { timeout: 20000 });
  await mobile.waitForTimeout(300);
}
await mobile.evaluate(() => window.scrollTo(0, 0));
await mobile.screenshot({ path: `${out}/scanner.png`, fullPage: true });
console.log(`${out}/scanner.png`);

await browser.close();

// Regenerates docs/img/phone.png and docs/img/pc.png from the real panel code with demo data.
// Run from the repo root (Playwright needed):  node scripts/screenshots/shoot.js
const { chromium } = require("playwright");
const path = require("path");
const http = require("http");
const fs = require("fs");

const root = path.resolve(__dirname, "../..");
const here = "/scripts/screenshots/";
const types = { ".html": "text/html", ".js": "text/javascript", ".png": "image/png", ".css": "text/css" };

(async () => {
  // Served over http: the panel is an ES module, which file:// won't load.
  const server = http.createServer((req, res) => {
    const file = path.join(root, decodeURIComponent(new URL(req.url, "http://x").pathname));
    if (!file.startsWith(root) || !fs.existsSync(file)) return res.writeHead(404).end();
    res.writeHead(200, { "content-type": types[path.extname(file)] || "application/octet-stream" });
    fs.createReadStream(file).pipe(res);
  }).listen(0);
  const base = `http://127.0.0.1:${server.address().port}${here}`;
  fs.mkdirSync(path.join(__dirname, "raw"), { recursive: true });
  const browser = await chromium.launch();

  const shot = async (url, viewport, out, opts = {}) => {
    const page = await browser.newPage({ viewport, deviceScaleFactor: 2 });
    page.on("pageerror", (e) => { console.error(`${url}: ${e.message}`); process.exitCode = 1; });
    await page.goto(base + url);
    await page.waitForFunction(() => document.body.dataset.ready === "1" || !!document.getElementById("list"));
    await page.waitForTimeout(300);
    if (opts.element) await page.locator(opts.element).screenshot({ path: out, omitBackground: true });
    else await page.screenshot({ path: out });
    console.log("wrote", path.relative(root, out));
    await page.close();
  };
  const raw = (f) => path.join(__dirname, "raw", f);
  await shot("demo.html?view=phone", { width: 388, height: 868 }, raw("phone.png"));
  await shot("notifications.html", { width: 388, height: 868 }, raw("notifications.png"));
  await shot("demo.html?view=pc", { width: 1280, height: 1640 }, raw("pc.png"));
  for (const kind of ["phone", "pc"]) {
    await shot(`frame.html?kind=${kind}`, { width: 1500, height: 1950 }, path.join(root, "docs/img", `${kind}.png`),
      { element: "#stage" });
  }
  await browser.close();
  server.close();
})();

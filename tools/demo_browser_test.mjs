import puppeteer from "puppeteer-core";
const URL = "http://localhost:8765/index.html";
const opts = { executablePath: "/usr/bin/google-chrome", headless: "new", userDataDir: "/tmp/chrome-prof", args: ["--no-sandbox", "--disable-gpu"] };
async function open(label) {
  const browser = await puppeteer.launch(opts);
  const page = await browser.newPage();
  await page.setViewport({ width: 800, height: 1100 });
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push("console: " + m.text()); });
  page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
  page.on("requestfailed", (r) => errors.push("requestfailed: " + r.url().slice(0, 100)));
  await page.goto(URL);
  await page.waitForFunction(() => !document.getElementById("start").disabled, { timeout: 90000 });
  console.log(label, "status:", await page.$eval("#status", (e) => e.textContent));
  return { browser, page, errors };
}
let { browser, page, errors } = await open("RUN 1");
await page.click("#start");
await page.waitForFunction(() => document.getElementById("firstReport").textContent.includes("Needs you"), { timeout: 60000 });
console.log("RUN 1 first report:\n" + await page.$eval("#firstReport", (e) => e.innerText));
await page.screenshot({ path: "/downloads/eon-demo-1-first-run.png", fullPage: true });
console.log("RUN 1 errors:", JSON.stringify(errors));
await browser.close();
({ browser, page, errors } = await open("RUN 2 (new browser process, same profile)"));
await page.waitForFunction(() => document.getElementById("goals").textContent.includes("Watch Hacker News"), { timeout: 30000 });
console.log("RUN 2 goals:\n" + await page.$eval("#goals", (e) => e.innerText));
await page.screenshot({ path: "/downloads/eon-demo-2-after-reopen.png", fullPage: true });
console.log("RUN 2 errors:", JSON.stringify(errors));
await browser.close();

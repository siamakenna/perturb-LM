import { pathToFileURL } from "node:url";
import assert from "node:assert/strict";
import { chromium } from "playwright";

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH,
});
try {
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(
    process.argv[2]
      ? pathToFileURL(process.argv[2]).href
      : new URL("../../../site/index.html", import.meta.url).href,
  );
  for (const width of [320, 390, 540, 768, 960, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    assert.equal(
      await page.evaluate(() => document.documentElement.scrollWidth),
      width,
    );
  }
  const labels = ["ABCDABEFGHIJ", "ABCDEFAGKLMB", "ABCDQREGFHIB"];
  const status = page.getByRole("status");
  const wells = page.locator("#plates button");
  assert.equal(await wells.count(), 12);
  for (const plate of [false, true])
    for (const well of [false, true]) {
      await page.locator("#plate").setChecked(plate);
      await page.locator("#well").setChecked(well);
      for (let i = 0; i < 12; i++) {
        await wells.nth(i).click();
        const allowed = [...labels.join("")].filter(
          (_, j) => j !== i && (!plate || j >= 12) && (!well || j % 12 !== i),
        );
        const n = allowed.filter((x) => x === labels[0][i]).length;
        assert.equal(
          await page.locator("#score").innerText(),
          n +
            (n === 1 ? " match" : " matches") +
            " / " +
            allowed.length +
            " candidates",
        );
        assert.equal((await status.innerText()).includes("undefined"), n === 0);
      }
    }
  await page.locator("#reset").click();
  assert.equal(await wells.nth(1).getAttribute("aria-pressed"), "true");
  assert.equal(
    await page.locator("#score").innerText(),
    "2 matches / 22 candidates",
  );
  if (process.argv[2]) {
    assert.ok(await page.locator("#output").isVisible());
    for (const method of ["ridge1", "ridge100", "cosine"]) {
      await page.selectOption("#mapping", method);
      for (const effect of ["0", "1", "2"]) {
        await page.selectOption("#bias", effect);
        assert.equal(await page.innerText("#np"), await page.innerText("#sk"));
        assert.ok(Number(await page.innerText("#gap")) <= 1e-10);
      }
    }
    await page.selectOption("#limit", "36");
    assert.equal(await page.locator("#ranking .rank:not(.header)").count(), 22);
    await wells.nth(9).click();
    assert.equal(await page.innerText("#np"), "Undefined");
    await page.locator("#reset").click();
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.click("#save"),
    ]);
    assert.equal(download.suggestedFilename(), "synthetic-ranking.json");
  }
  assert.deepEqual(errors, []);
  console.log("48 gallery states, six widths and reset passed");
} finally {
  await browser.close();
}

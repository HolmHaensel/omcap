// Panorama guide (REQ-F78) over the simulated Wi-Fi camera, at 1280 px and 390 px. Each test stands for a fault
// that was found by hand on 2026-12-27.
const { test, expect } = require('@playwright/test');
const { useFake, addShot } = require('./fake');

async function openApp(page, over) {
  const cam = await useFake(page, over);
  addShot(cam); // a picture from before the series
  await page.goto('/');
  await expect(page.locator('#app')).toBeVisible();
  await expect.poll(() => page.locator('#live').evaluate(e => e.naturalWidth)).toBeGreaterThan(0);
  return cam;
}
const chip = page => page.locator('#focusChipText');
const press = (page, sel) => page.locator(sel).evaluate(e => e.click()); // position on the page: see B06
const posts = (cam, p) => cam.log.filter(l => l.method === 'POST' && l.path === p);

async function start(page) {
  await press(page, '#panoGo');
  await expect(chip(page)).toContainText('Panorama on.');
}
async function shoot(page, n) {
  await press(page, '#shoot');
  await expect(chip(page)).toContainText(`${n} taken ·`, { timeout: 10000 });
  if (n === 1) await press(page, '[data-pd=right]'); // the simulated picture does not move
}

test.afterEach(async ({}, info) => {
  if (info.cam) expect(info.cam.errors || [], 'no JavaScript errors on the page').toEqual([]);
});

test('a picture counts when it is saved, and only the pictures of the series are joined', async ({ page }, info) => {
  const cam = info.cam = await openApp(page, { saveDelayMs: 700 });
  await start(page);
  await press(page, '#shoot');
  await press(page, '#shoot'); // pressed twice: still one picture
  await expect(chip(page)).toContainText('0 taken, saving…');
  await expect(chip(page)).toContainText('1 taken ·', { timeout: 10000 });
  expect(posts(cam, '/api/shoot').length).toBe(1);
  await press(page, '[data-pd=right]');
  await shoot(page, 2);
  const texts = [];
  await page.exposeFunction('chipText', t => texts.push(t));
  await page.evaluate(() => new MutationObserver(() => chipText(document.querySelector('#focusChipText').textContent))
    .observe(document.querySelector('#focusChipText'), { childList: true, characterData: true, subtree: true }));
  await press(page, '#panoJoin');
  await expect(page.locator('#viewer')).toBeVisible({ timeout: 10000 });
  expect(posts(cam, '/api/panorama').map(l => l.body.shots.map(s => s.path))).toEqual([cam.card.slice(1).map(f => f.path)]);
  expect(texts.some(t => /Joining 2 pictures: \d+ %/.test(t)), texts.join('\n')).toBe(true);
  expect(texts.filter(t => /\d+ of \d+/.test(t)), 'no second number of pictures').toEqual([]);
});

test('a release without a picture does not count', async ({ page }, info) => {
  const cam = info.cam = await openApp(page, { shootFail: 'Camera did not release: no focus found' });
  await start(page);
  await press(page, '#shoot');
  await expect(page.locator('#msg')).toContainText('no focus');
  await expect(chip(page)).not.toContainText('taken');
  cam.shootFail = null;
  await shoot(page, 1);
});

test('a picture taken on the body is reported and nothing is joined', async ({ page }, info) => {
  const cam = info.cam = await openApp(page);
  await start(page);
  await shoot(page, 1);
  await shoot(page, 2);
  addShot(cam);
  await press(page, '#panoJoin');
  await expect(page.locator('#msg')).toContainText('Found 3 new pictures on the card, but 2 were taken here');
  expect(posts(cam, '/api/panorama')).toEqual([]);
});

for (const [name, end] of [['the Panorama button', '#panoGo'], ['Cancel', '#panoEnd'], ['Finish and join', '#panoJoin']]) {
  test(`Star AF is back after ${name}`, async ({ page }, info) => {
    info.cam = await openApp(page);
    const on = page.locator('#starAfOn'), label = page.locator('#starAfLab');
    if (!await on.isChecked()) await press(page, '#starAfOn');
    await expect(page.locator('body')).toHaveClass(/astro/);
    await start(page);
    await expect(label).toBeHidden();
    await shoot(page, 1);
    await shoot(page, 2);
    await press(page, end);
    await expect(page.locator('body')).not.toHaveClass(/pano/, { timeout: 10000 });
    await expect(label).not.toHaveCSS('display', 'none');
    await expect(on).toBeChecked();
    await expect(page.locator('body')).toHaveClass(/astro/);
  });
}

test('Star AF is back when the page is reloaded during a panorama', async ({ page }, info) => {
  info.cam = await openApp(page);
  if (!await page.locator('#starAfOn').isChecked()) await press(page, '#starAfOn');
  await start(page);
  await page.reload();
  await expect(page.locator('#app')).toBeVisible();
  await expect(page.locator('#starAfOn')).toBeChecked();
  await expect(page.locator('body')).toHaveClass(/astro/);
});

test('viewer shows the shooting data and the place of the panorama', async ({ page }, info) => {
  info.cam = await openApp(page);
  await start(page);
  await shoot(page, 1);
  await shoot(page, 2);
  await press(page, '#panoJoin');
  await expect(page.locator('#vStrip')).toContainText('1/125', { timeout: 10000 });
  while (await page.locator('#vPanel').isHidden()) await press(page, '#vInfoBtn');
  await expect(page.locator('#vExif')).toContainText('2 pictures, values of the first one');
  await expect(page.locator('#vExif')).toContainText('10.50000, 20.25000');
});

test('viewer stops at the edge of the panorama', async ({ page }, info) => {
  info.cam = await openApp(page);
  await page.evaluate(() => openViewer([localShot({ name: 'PANO_20260101120000_2.jpg', mtime: 1 })], 0));
  await expect.poll(() => page.locator('#vImg').evaluate(e => e.naturalWidth)).toBe(3000);
  const gap = await page.evaluate(() => { // zoomed in and dragged far to the right: no empty strip beside the picture
    vZoomTo(3, 0, 0); vZoom.x = 1e5; vZoom.y = 1e5; vZoomClamp();
    const b = $('#vImgBox').getBoundingClientRect(), i = $('#vImg'), k = Math.min(b.width / i.naturalWidth, b.height / i.naturalHeight) * vZoom.s;
    return [vZoom.x - Math.max(0, i.naturalWidth * k - b.width) / 2, vZoom.y - Math.max(0, i.naturalHeight * k - b.height) / 2];
  });
  expect(Math.max(...gap.map(Math.abs))).toBeLessThan(1);
});

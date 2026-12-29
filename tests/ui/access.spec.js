// Keyboard, screen reader names and the layout of the page (WCAG 2.2 AA is the goal, see design/DESIGN.md)
const { test, expect } = require('@playwright/test');
const { useFake, usbCam, addShot, wifiProps } = require('./fake');

const posts = (cam, path) => cam.log.filter(r => r.method === 'POST' && r.path === path);
const focusId = page => page.evaluate(() => document.activeElement.id);
async function open(page, over = {}) {
  const cam = await useFake(page, over);
  await page.goto('/');
  await expect(page.locator('#lvStop')).toBeVisible();
  return cam;
}
const desktop = info => test.skip(info.project.name !== 'desktop-1280', 'layout of the computer');
const CONNECTIONS = { 'Wi-Fi': () => ({}), USB: usbCam };

for (const [name, over] of Object.entries(CONNECTIONS)) {
  test(`${name}: Playback by keyboard, nothing behind it takes a key`, async ({ page }) => {
    const cam = newCard(await open(page, over()));
    await page.evaluate(() => gallery(true));
    await page.locator('#hdrPlay').focus();
    await page.keyboard.press('Enter');
    expect(await focusId(page)).toBe('galOv');
    const tile = page.locator('#galBody .tile').first();
    await expect(tile).toHaveAccessibleName(/P0000002/);
    await tile.focus();
    await page.keyboard.press('Enter');
    await expect(page.locator('#viewer')).toBeVisible();
    expect(await focusId(page)).toBe('viewer');
    await page.keyboard.press('Space'); // before: pressed Take picture behind the viewer
    for (let i = 0; i < 25; i++) {
      await page.keyboard.press('Tab');
      expect(await page.evaluate(() => document.activeElement === document.body || !!document.activeElement.closest('#viewer'))).toBe(true);
    }
    expect(posts(cam, '/api/shoot')).toHaveLength(0);
    await page.keyboard.press('Escape');
    await expect(tile).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(page.locator('#galOv')).toBeHidden();
    expect(await focusId(page)).toBe('hdrPlay');
  });

  test(`${name}: pictures are selected by keyboard`, async ({ page }) => {
    newCard(await open(page, over()));
    await page.evaluate(() => gallery(true));
    await page.locator('#hdrPlay').click();
    await page.locator('#galSelect').click();
    const tile = page.locator('#galBody .tile').first();
    await expect(tile).toHaveAttribute('aria-pressed', 'false');
    await tile.focus();
    await page.keyboard.press('Space');
    await expect(tile).toHaveAttribute('aria-pressed', 'true');
    await expect(page.locator('#galSaveSel')).toHaveText('Save selected (1)');
  });

  test(`${name}: AF target by keyboard`, async ({ page }) => {
    const o = over();
    if (o.features) o.features = [...o.features, 'af_area'];
    const cam = await open(page, o);
    const grid = page.locator('#afGrid');
    await expect(grid).toHaveAttribute('tabindex', '0');
    await grid.focus();
    await page.keyboard.press('ArrowRight');
    await page.keyboard.press('ArrowUp');
    await expect(page.locator('#afInfo')).toHaveText('Row 4, column 6');
    expect(posts(cam, '/api/afarea')).toHaveLength(0); // nothing is sent before Enter
    await page.keyboard.press('Enter');
    await expect.poll(() => posts(cam, '/api/afarea').map(r => r.body)).toEqual([{ field: 33 }]);
    for (let i = 0; i < 12; i++) await page.keyboard.press('ArrowLeft');
    await expect(page.locator('#afInfo')).toHaveText('Row 4, column 1'); // stops at the edge
    await page.keyboard.press('Escape');
    await expect(page.locator('#afInfo')).toHaveText('Row 4, column 6');
  });

  test(`${name}: Options hold the clock, GPS and live view switches`, async ({ page }) => {
    await open(page, over());
    await page.locator('#layoutBtn').click();
    const dlg = page.locator('#layoutDlg');
    for (const id of ['#clkAuto', '#gpsTag']) await expect(dlg.locator(id)).toBeVisible();
    await expect(dlg.locator('#focusTone')).toBeVisible({ visible: name === 'Wi-Fi' }); // over USB the camera beeps itself
    await expect(page.locator('[data-id=transfer] #gpsTag')).toHaveCount(0);
    await dlg.locator('#layoutDet summary').click();
    await expect(dlg.getByRole('checkbox', { name: 'Save to' })).toBeChecked();
    const down = dlg.getByRole('button', { name: 'Move LV super control panel down' });
    await down.focus();
    await page.keyboard.press('Enter');
    await expect(down).toBeFocused(); // the list is rebuilt
    await page.keyboard.press('Escape');
    expect(await focusId(page)).toBe('layoutBtn');
  });

  test(`${name}: a failed release does not say "Picture taken"`, async ({ page }) => {
    await open(page, { ...over(), shootFail: 'No focus' });
    await page.locator('#shoot').click();
    await expect(page.locator('#msg')).toHaveText(/^No picture taken: /);
    await expect(page.locator('#msg')).toHaveAttribute('role', 'status');
  });

  test(`${name}: camera gone, the old picture looks old and the message says so`, async ({ page }) => {
    const cam = await open(page, over());
    cam.gone = true;
    await expect(page.locator('#viewport')).toHaveClass(/stale/);
    await expect(page.locator('#msg')).toHaveText(/Camera not found/);
    await expect(page.locator('#shoot')).toHaveAttribute('aria-disabled', 'true');
    await page.locator('#shoot').dispatchEvent('click');
    expect(posts(cam, '/api/shoot')).toHaveLength(0);
    cam.gone = false;
    await expect(page.locator('#viewport')).not.toHaveClass(/stale/);
    await expect(page.locator('#shoot')).not.toHaveAttribute('aria-disabled');
    await expect(page.locator('#msg')).toHaveText('Live view running');
  });

  test(`${name}: Take picture and the tools are on screen in common windows`, async ({ page }, info) => {
    desktop(info);
    await open(page, over());
    for (const [width, height] of [[1280, 720], [1366, 768], [1440, 900], [1920, 1080]]) {
      await page.setViewportSize({ width, height });
      for (const id of ['#shoot', '#lvStop', '#msg']) await expect(page.locator(id), `${id} at ${width}x${height}`).toBeInViewport({ ratio: 1 });
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollHeight - innerHeight)).toBeLessThanOrEqual(0);
    }
  });

  test(`${name}: Movie mode puts recording on the main button`, async ({ page }) => {
    const o = over(), cam = await open(page, { ...o, props: { ...wifiProps(), ...(o.props || {}), takemode: { value: 'movie', writable: true, enum: ['P', 'movie'] } }, features: o.features && [...o.features, 'movie'] });
    await expect(page.locator('#movMain')).toHaveText('Start recording');
    await page.locator('#movMain').click();
    await expect.poll(() => posts(cam, '/api/movie').map(r => r.body)).toEqual([{ action: 'start' }]);
  });
}

function newCard(cam) { addShot(cam); addShot(cam); return cam; }

test('Wi-Fi: Size keeps its place when Auto is switched', async ({ page }, info) => {
  desktop(info);
  await open(page);
  await expect(page.locator('#lvAids')).toBeVisible(); // the tools appear with the first picture
  const x = () => page.evaluate(() => ['#lvqty', '#lvAuto', '#panoGo'].map(q => Math.round(document.querySelector(q).getBoundingClientRect().x)));
  const before = await x();
  await page.locator('#lvAutoLab').click();
  await expect(page.locator('#lvAuto')).not.toBeChecked();
  expect(await x()).toEqual(before);
  await page.locator('#lvAutoLab').click();
  expect(await x()).toEqual(before);
});

test('focus is not hidden behind the shutter block', async ({ page }, info) => {
  desktop(info);
  await open(page, { props: { ...wifiProps(), takemode: { value: 'P', writable: true, enum: ['P', 'M'] } } });
  for (const id of ['#ivStart', '#brFrames', '#brStart', '#gal img, #galOpen']) {
    const e = page.locator(id).first();
    await page.locator('#propsReload').focus();
    await e.focus();
    expect(await e.evaluate(n => { const r = n.getBoundingClientRect(), h = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return n.contains(h) || h.contains(n) && !h.closest('[data-id=shutter]'); }), id).toBe(true);
  }
});

test('start page: help when no camera is found', async ({ page }) => {
  const cam = await useFake(page, { connected: null, found: { wifi: false, usb: false } });
  await page.goto('/');
  await expect(page.locator('#startHelp')).toBeVisible();
  cam.found = { wifi: true, usb: false };
  await expect(page.locator('#startHelp')).toBeHidden({ timeout: 10000 });
});

test('Wi-Fi: a camera that cannot be reached is named in plain words', async ({ page }) => {
  await open(page, { shootFail: 'switch_cammode.cgi: <urlopen error [Errno 61] Connection refused>' });
  await page.locator('#shoot').click();
  await expect(page.locator('#msg')).toHaveText(/Camera not found/);
  await expect(page.locator('#msg')).not.toHaveText(/cgi/);
});

test('read-only: the empty live view says why it cannot start', async ({ page }) => {
  await useFake(page, { readOnly: true, live: false });
  await page.goto('/');
  await expect(page.locator('#lvOffHint')).toContainText('--allow-write');
  await expect(page.locator('#lvStart')).toBeHidden();
});

// Browser scenarios of the E-M1 Capture page (REQ-Q08), run at 1280 px and 390 px against fake.js.
// B02 pending/success, B03 failed/recovery, B04 zoom/drag, B06 responsive layout, B08 disconnect/reconnect.
// They check what main does today; gaps against the design contract are listed in tests/ui/README.md.
const { test, expect } = require('@playwright/test');
const { useFake } = require('./fake');

async function openApp(page, over) {
  const cam = await useFake(page, over);
  await page.goto('/');
  await expect(page.locator('#app')).toBeVisible();
  await expect(page.locator('#props label[data-id=isospeedvalue] select')).toBeVisible();
  return cam;
}
const sets = cam => cam.log.filter(l => l.path === '/api/set');
const iso = page => page.locator('#props label[data-id=isospeedvalue] select');

test.afterEach(async ({}, info) => {
  const cam = info.cam;
  if (cam) expect(cam.errors || [], 'no JavaScript errors on the page').toEqual([]);
});

test('B02 pending/success: one request, no early success, the confirmed value shows', async ({ page }, info) => {
  const cam = info.cam = await openApp(page, { setDelayMs: 800, setConfirm: '400' });
  await iso(page).selectOption('800');
  await page.waitForTimeout(300); // request still open
  await expect(page.locator('#msg')).not.toContainText('ISO sensitivity:');
  expect(cam.props.isospeedvalue.value).toBe('200');
  await expect(page.locator('#msg')).toContainText('ISO sensitivity: 400');
  await expect(iso(page)).toHaveValue('400'); // what the camera took, not what was asked
  await expect(page.locator('#msg')).not.toHaveClass(/warn/);
  expect(sets(cam)).toEqual([{ method: 'POST', path: '/api/set', body: { prop: 'isospeedvalue', value: '800' } }]);
});

test('B03 failed/recovery: error shown, old value back, a second try works', async ({ page }, info) => {
  const cam = info.cam = await openApp(page, { setFail: 'Camera busy' });
  await iso(page).selectOption('800');
  await expect(page.locator('#msg')).toHaveClass(/warn/);
  await expect(page.locator('#msg')).toContainText('Camera busy');
  await expect(iso(page)).toHaveValue('200');
  expect(cam.props.isospeedvalue.value).toBe('200');
  cam.setFail = null;
  await iso(page).selectOption('1600');
  await expect(iso(page)).toHaveValue('1600');
  await expect(page.locator('#msg')).not.toHaveClass(/warn/);
  expect(sets(cam).map(s => s.body.value)).toEqual(['800', '1600']);
});

test('B04 zoom/drag: 2x pans the picture, a drag sends no AF target, 1x returns to fit', async ({ page }, info) => {
  const cam = info.cam = await openApp(page);
  const vp = page.locator('#viewport'), layer = page.locator('#zoomLayer');
  await expect(page.locator('#live')).toHaveJSProperty('complete', true);
  // control: a plain click on the picture does set an AF target, so the drag check below means something
  const b = await vp.boundingBox();
  await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
  await expect.poll(() => cam.log.filter(l => l.method === 'POST' && l.path === '/api/afarea').length).toBe(1);
  await page.locator('[data-z="2"]').click();
  await expect(vp).toHaveClass(/wzoom/);
  await expect(layer).toHaveCSS('transform', /matrix\(2, 0, 0, 2,/);
  const before = await layer.evaluate(e => e.style.transform);
  const scrollY = await page.evaluate(() => window.scrollY);
  await page.mouse.move(b.x + b.width * 0.6, b.y + b.height * 0.6);
  await page.mouse.down();
  await page.mouse.move(b.x + b.width * 0.4, b.y + b.height * 0.45, { steps: 8 });
  await page.mouse.up();
  expect(await layer.evaluate(e => e.style.transform)).not.toBe(before);
  expect(await page.evaluate(() => window.scrollY)).toBe(scrollY);
  await page.waitForTimeout(1600); // longer than the page's state poll (1.5 s)
  expect(cam.log.filter(l => l.method === 'POST' && l.path === '/api/afarea').length).toBe(1);
  await page.locator('[data-z="1"]').click();
  await expect(vp).not.toHaveClass(/wzoom/);
  await expect(layer).toHaveCSS('transform', /matrix\(1, 0, 0, 1, 0, 0\)|none/);
});

async function reachable(page, sel) {
  const width = page.viewportSize().width, el = page.locator(sel);
  // scroll it to the middle, as a user would: the sticky shutter bar may cover the bottom edge of the screen
  await el.evaluate(e => e.scrollIntoView({ block: 'center', inline: 'nearest' }));
  await expect(el, sel).toBeVisible();
  const r = await el.boundingBox();
  expect.soft(r.x, sel + ' left edge').toBeGreaterThanOrEqual(0);
  expect.soft(r.x + r.width, sel + ' right edge').toBeLessThanOrEqual(width + 0.5);
  // the control's centre is not covered by another element (it would get the click)
  const hit = await page.evaluate(([x, y, s]) => {
    const t = document.elementFromPoint(x, y), own = document.querySelector(s);
    return !!t && (t === own || own.contains(t));
  }, [r.x + r.width / 2, r.y + r.height / 2, sel]);
  expect.soft(hit, sel + ' not covered').toBe(true);
}

test('B06 responsive: no sideways scrolling, shutter, Disconnect and settings reachable', async ({ page }, info) => {
  info.cam = await openApp(page);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize().width);
  for (const sel of ['#shoot', '#half', '#discon', '#props label[data-id=isospeedvalue] select']) await reachable(page, sel);
});

test('B06 responsive: Stop live view reachable', async ({ page }, info) => {
  // Regression (found by this test 2026-12-12): the invisible Star AF checkbox (.tog input, absolute) sat over
  // "Stop live view" when the toolbar scrolled sideways at 390 px, because .tog was not positioned. Font-dependent.
  info.cam = await openApp(page);
  await reachable(page, '#lvStop');
});

test('B08 disconnect/reconnect: lost Wi-Fi shown, lost session goes to the start screen, one auto-connect', async ({ page }, info) => {
  // the browser used Wi-Fi last time, as a real user's does: the start screen may auto-connect once per page load
  await page.addInitScript(() => localStorage.setItem('omcap.connection', 'wifi'));
  const cam = info.cam = await openApp(page);
  cam.gone = true;
  await expect(page.locator('#lvSize')).toContainText('Camera not found');
  cam.gone = false;
  await expect(page.locator('#lvSize')).not.toContainText('Camera not found');
  // the server loses the session and the camera is gone: back to the start screen, no old values, no retry loop
  cam.lost = true; cam.connected = null; cam.found.wifi = false;
  await expect(page.locator('#start')).toBeVisible({ timeout: 10000 });
  await expect(page.locator('#app')).toBeHidden();
  const n = cam.log.length;
  await page.waitForTimeout(6000);
  const polls = cam.log.slice(n);
  expect(polls.filter(l => l.path === '/api/connect').length, 'no connect while no camera is found').toBe(0);
  expect(polls.filter(l => l.path === '/api/connections').length, 'start screen polls slowly').toBeLessThanOrEqual(4);
  // the camera is back: one automatic connect, the settings are read again
  cam.props.isospeedvalue.value = '1600';
  cam.found.wifi = true;
  const m = cam.log.length;
  await expect(page.locator('#app')).toBeVisible({ timeout: 10000 });
  await expect(iso(page)).toHaveValue('1600');
  await page.waitForTimeout(3000);
  expect(cam.log.slice(m).filter(l => l.path === '/api/connect').length, 'exactly one auto-connect').toBe(1);
  expect(cam.log.slice(m).some(l => l.path === '/api/props')).toBe(true);
});

test('camera clock: set by itself, shown once, can be switched off', async ({ page }, info) => {
  const cam = info.cam = await openApp(page, { type: 'usb', clock: { auto: true, set_at: 1, diff: -25, error: null } });
  await expect(page.locator('#clkInfo')).toHaveText('Camera clock set (was 25 s behind)');
  await expect(page.locator('#msg')).toHaveText('Camera clock set (was 25 s behind)');
  const opt = page.locator('#clkAuto');
  await expect(opt).toBeChecked();
  const change = on => page.evaluate(v => { const c = document.querySelector('#clkAuto'); c.checked = v; return c.onchange(); }, on);
  await change(false);
  expect(cam.log.filter(l => l.path === '/api/clock').map(l => l.body)).toEqual([{ auto: false }]);
  await page.reload();
  await expect(page.locator('#app')).toBeVisible();
  await expect(opt).not.toBeChecked();
  cam.clockFail = 'disk full';
  await change(true);
  await expect(opt).not.toBeChecked();
});

test('GPS: off by default, no question and no location request until it is switched on', async ({ page }, info) => {
  await page.addInitScript(() => {
    window.geoAsked = 0;
    navigator.geolocation.watchPosition = ok => { window.geoAsked++; ok({ coords: { latitude: 1, longitude: 2, altitude: null, accuracy: 9 } }); return 1; };
  });
  const cam = info.cam = await openApp(page);
  await expect(page.locator('#gpsTag')).not.toBeChecked();
  expect(await page.evaluate(() => window.geoAsked)).toBe(0);
  expect(cam.log.filter(l => l.path === '/api/position')).toEqual([]);
  await page.evaluate(() => { const c = document.querySelector('#gpsTag'); c.checked = true; return c.onchange(); });
  await page.reload(); // switched on once: from then on by itself
  await expect(page.locator('#gpsTag')).toBeChecked();
  await expect.poll(() => page.evaluate(() => window.geoAsked)).toBe(1);
  await expect.poll(() => cam.log.filter(l => l.path === '/api/position' && l.body.lat === 1).length).toBeGreaterThan(0);
});

test('Disconnect in another tab: this tab goes to the start screen and does not connect again', async ({ page }, info) => {
  await page.addInitScript(() => localStorage.setItem('omcap.connection', 'wifi'));
  const cam = info.cam = await openApp(page);
  cam.connected = null; cam.stayOff = true; // the other tab pressed Disconnect, the camera is still in reach
  await expect(page.locator('#start')).toBeVisible({ timeout: 10000 });
  const n = cam.log.length;
  await page.waitForTimeout(6000); // two polls and the countdown
  expect(cam.log.slice(n).filter(l => l.path === '/api/connect')).toEqual([]);
  await page.locator('#startGo').click(); // a click connects as before
  await expect(page.locator('#app')).toBeVisible();
  expect(cam.stayOff).toBe(false);
});

test('A click on Connect while the page looks for cameras: one connect, no countdown afterwards', async ({ page }, info) => {
  await page.addInitScript(() => localStorage.setItem('omcap.connection', 'wifi'));
  const cam = info.cam = await useFake(page, { connected: null, connectionsDelayMs: 600, connectDelayMs: 1000 });
  await page.goto('/');
  await page.locator('.ctile[data-conn=wifi]').click(); // before the first answer of /api/connections
  await expect(page.locator('#app')).toBeVisible({ timeout: 10000 });
  await page.waitForTimeout(3000);
  expect(cam.log.filter(l => l.path === '/api/connect').length).toBe(1);
});

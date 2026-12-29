// Panorama guide (REQ-F78, REQ-F24) at 1280 px and 390 px: single faults that were found by hand on 2026-12-27, then
// the whole way over Wi-Fi and USB with a live view that turns.
const { test, expect } = require('@playwright/test');
const { useFake, addShot, usbCam } = require('./fake');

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
}

test.afterEach(async ({}, info) => {
  if (info.cam) expect(info.cam.errors || [], 'no JavaScript errors on the page').toEqual([]);
});

test('a picture counts when it is saved, and only the pictures of the series are joined', async ({ page }, info) => {
  const { cam, pics } = await turning(page, info, { saveDelayMs: 700 });
  cam.frame = pics[0];
  await page.waitForTimeout(500); // the first view is on screen
  await press(page, '#shoot');
  await press(page, '#shoot'); // pressed twice: still one picture
  await expect(chip(page)).toContainText('0 taken, saving…');
  await expect(chip(page)).toContainText('1 taken ·', { timeout: 10000 });
  expect(posts(cam, '/api/shoot').length).toBe(1);
  cam.frame = pics[1].half;
  await page.waitForTimeout(700);
  cam.frame = pics[1]; // the page finds the direction and takes this one
  await expect(chip(page)).toContainText('2 taken ·', { timeout: 10000 });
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
  const { cam, pics } = await turning(page, info);
  await series(page, cam, pics.slice(0, 2));
  addShot(cam);
  await press(page, '#panoJoin');
  await expect(page.locator('#msg')).toContainText('Found 3 new pictures on the card, but 2 were taken here');
  expect(posts(cam, '/api/panorama')).toEqual([]);
});

// "Finish and join" is part of the whole way below
for (const [name, end] of [['the Panorama button', '#panoGo'], ['Cancel', '#panoEnd']]) {
  test(`Star AF is back after ${name}`, async ({ page }, info) => {
    const cam = info.cam = await openApp(page), pics = await pictures(page, 2);
    const on = page.locator('#starAfOn'), label = page.locator('#starAfLab');
    if (!await on.isChecked()) await press(page, '#starAfOn');
    await expect(page.locator('body')).toHaveClass(/astro/);
    await start(page);
    await expect(label).toBeHidden();
    await series(page, cam, pics);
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
  const { cam, pics } = await turning(page, info);
  await series(page, cam, pics.slice(0, 2));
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

/* The whole way: the live view turns, so the page finds the direction and the overlap itself */
const W = 640, STEP = Math.round(W * 0.62); // turn per picture: inside the range the page calls good

// live pictures of one wide scene, `n` views from left to right
// near: big plain things in front that move 15 % further than the background (parallax); steps: turn of each view
async function views(page, n, { near = false, steps = Array.from({ length: n }, (_, i) => i * STEP) } = {}) {
  const urls = await page.evaluate(([w, turns, near]) => {
    const h = 480, c = document.createElement('canvas'), g = c.getContext('2d'); c.width = 2 * w + Math.max(...turns); c.height = h;
    let s = 7; const rnd = () => (s = s * 16807 % 2147483647) / 2147483647; // the same scene in every run
    for (let i = 0; i < 900; i++) {
      g.fillStyle = `hsl(${rnd() * 360} 40% ${10 + rnd() * 80}%)`;
      g.fillRect(rnd() * c.width - 40, rnd() * h - 40, 20 + rnd() * 90, 20 + rnd() * 90);
    }
    return turns.map(t => {
      const o = document.createElement('canvas'), k = o.getContext('2d'); o.width = w; o.height = h;
      k.drawImage(c, -t, 0);
      if (near) for (let x = 60, i = 0; x < 3 * c.width; x += 330, i++) {
        k.fillStyle = ['#ddd', '#222', '#b33'][i % 3]; k.fillRect(x - t * 1.15, 200 + i % 2 * 60, 190 + i % 4 * 20, h);
      }
      return o.toDataURL('image/jpeg', 0.9);
    });
  }, [W, steps, near]);
  return urls.map(u => Buffer.from(u.split(',')[1], 'base64'));
}
// n pictures, each with the view half way to it
async function pictures(page, n) {
  const v = await views(page, 2 * n - 1, { steps: Array.from({ length: 2 * n - 1 }, (_, i) => Math.round(i * STEP / 2)) });
  return Array.from({ length: n }, (_, i) => Object.assign(v[2 * i], { half: v[2 * i - 1] }));
}

async function turning(page, info, over) {
  const cam = info.cam = await openApp(page, over), pics = await pictures(page, 3);
  await start(page);
  return { cam, pics };
}
async function series(page, cam, pics) {
  for (let i = 0; i < pics.length; i++) {
    if (i) { cam.frame = pics[i].half; await page.waitForTimeout(700); } // the camera turns, it does not jump
    cam.frame = pics[i];
    if (!i) { // the next ones are taken by the page
      await expect.poll(() => page.locator('#live').evaluate(e => e.naturalWidth)).toBe(W);
      await page.waitForTimeout(500); // the first view is on screen
      await page.locator('#shoot').click();
    }
    await expect(chip(page)).toContainText(`${i + 1} taken ·`, { timeout: 10000 });
  }
}

for (const [name, over] of [['Wi-Fi', () => ({})], ['USB', usbCam]]) {
  test(`whole way over ${name}: Star AF, three pictures, join, viewer, Star AF is back`, async ({ page }, info) => {
    const cam = info.cam = await openApp(page, over()), pics = await pictures(page, 3), body = page.locator('body');
    if (!await page.locator('#starAfOn').isChecked()) await press(page, '#starAfOn');
    await expect(body).toHaveClass(/astro/);
    await start(page);
    await series(page, cam, pics);
    await expect(body, 'stays red while Star AF is paused').toHaveClass(/astro/);
    await expect(page.locator('#props label[data-id=isospeedvalue] select'), 'the controls stay').toBeVisible();
    await page.locator('#panoJoin').click();
    await expect(page.locator('#viewer')).toBeVisible({ timeout: 10000 });
    const [join] = posts(cam, '/api/panorama').filter(l => l.body.shots);
    expect(join.body.shots.map(s => s.path)).toEqual(cam.card.slice(1).map(f => f.path));
    expect(join.body.way, 'direction found from the live view').toBe('right');
    expect(posts(cam, '/api/shoot').length).toBe(3);
    await page.keyboard.press('Escape');
    await expect(page.locator('#viewer')).toBeHidden();
    await expect(page.locator('#starAfLab')).toBeVisible();
    await expect(page.locator('#starAfOn')).toBeChecked();
    await press(page, '#starAfOn');
    await expect(body).not.toHaveClass(/astro/);
    if (name === 'Wi-Fi') expect(posts(cam, '/api/focushold')).toEqual([]); // USB only
  });
}

test('USB: the focus is held from the first picture and freed at the end', async ({ page }, info) => {
  const { cam, pics } = await turning(page, info, usbCam());
  await series(page, cam, pics.slice(0, 1));
  await expect.poll(() => cam.props.focusmode.value).toBe('1');
  await press(page, '#panoEnd');
  await expect.poll(() => cam.props.focusmode.value).toBe('2');
});

test('a failed join keeps the series and a second try works', async ({ page }, info) => {
  const { cam, pics } = await turning(page, info, { panoFail: 'timed out' });
  await series(page, cam, pics.slice(0, 2));
  await press(page, '#panoJoin');
  await expect(page.locator('#msg')).toContainText('timed out', { timeout: 10000 });
  await expect(page.locator('#panoJoin')).toHaveText('Try again');
  cam.panoFail = null;
  await press(page, '#panoJoin');
  await expect(page.locator('#viewer')).toBeVisible({ timeout: 10000 });
});

/* Automatic release: green and still */
for (const [name, over] of [['Wi-Fi', () => ({})], ['USB', usbCam]]) {
  test(`near objects over ${name}: turned step by step, one picture by itself, none while it moves`, async ({ page }, info) => {
    const cam = info.cam = await openApp(page, over());
    const steps = [0, 0.15, 0.3, 0.45, 0.58, 0.62].map(t => Math.round(t * W)), pics = await views(page, 6, { near: true, steps });
    await start(page);
    await series(page, cam, pics.slice(0, 1));
    await page.locator('#timerSel').evaluate(e => { e.value = '12'; }); // for the button only
    for (const p of pics.slice(1, 5)) { cam.frame = p; await page.waitForTimeout(400); }
    for (let i = 0; i < 6; i++) { cam.frame = pics[4 + i % 2]; await page.waitForTimeout(300); } // right place, not still
    expect(posts(cam, '/api/shoot').length, 'not while it moves').toBe(1);
    cam.frame = pics[5];
    await expect(chip(page)).toContainText('2 taken ·', { timeout: 10000 });
    await page.waitForTimeout(1500); // still the same view: no further picture
    expect(posts(cam, '/api/shoot').length).toBe(2);
  });
}

test('a failed automatic release is not repeated, the button still works', async ({ page }, info) => {
  const { cam, pics } = await turning(page, info);
  await series(page, cam, pics.slice(0, 1));
  cam.shootFail = 'Camera did not release: no focus found';
  cam.frame = pics[1].half;
  await page.waitForTimeout(700);
  cam.frame = pics[1];
  await expect.poll(() => posts(cam, '/api/shoot').length).toBe(2);
  await expect(chip(page)).toContainText('Good, take the picture', { timeout: 10000 });
  await page.waitForTimeout(1500);
  expect(posts(cam, '/api/shoot').length).toBe(2);
  cam.shootFail = null;
  await page.locator('#shoot').click();
  await expect(chip(page)).toContainText('2 taken ·', { timeout: 10000 });
});

test('a view that jumps is a guess: green, but released by hand', async ({ page }, info) => {
  const { cam, pics } = await turning(page, info);
  await series(page, cam, pics.slice(0, 1));
  cam.frame = pics[1];
  await expect(chip(page)).toContainText('Good, take the picture', { timeout: 10000 });
  await page.waitForTimeout(1500);
  expect(posts(cam, '/api/shoot').length).toBe(1);
  await page.locator('#shoot').click();
  await expect(chip(page)).toContainText('2 taken ·', { timeout: 10000 });
});

test('USB: with RAW only nothing is released until the record mode has a JPG', async ({ page }, info) => {
  const over = usbCam();
  over.props.recordmode = { value: '32', writable: true, enum: ['257', '32', '289'] };
  const cam = info.cam = await openApp(page, over), pics = await pictures(page, 2);
  await press(page, '#panoGo');
  await expect(chip(page)).toContainText('RAW alone cannot be joined');
  await press(page, '#shoot');
  await expect(page.locator('#msg')).toContainText('RAW alone cannot be joined');
  expect(posts(cam, '/api/shoot')).toEqual([]);
  await page.locator('#props label[data-id=recordmode] select').selectOption('289');
  await expect(chip(page)).toContainText('Panorama on.');
  await series(page, cam, pics.slice(0, 1));
  cam.props.recordmode.value = '32'; // changed on the body in the middle of the series
  cam.propsRev = 1;
  await expect(chip(page)).toContainText('1 taken · RAW alone cannot be joined', { timeout: 10000 });
  cam.frame = pics[1].half;
  await page.waitForTimeout(700);
  cam.frame = pics[1];
  await page.waitForTimeout(2500);
  expect(posts(cam, '/api/shoot').length, 'no automatic release either').toBe(1);
  cam.props.recordmode.value = '257';
  cam.propsRev = 2;
  await expect(chip(page)).toContainText('Good, take the picture', { timeout: 10000 }); // turned meanwhile: a guess, so by hand
  await press(page, '#shoot');
  await expect(chip(page)).toContainText('2 taken ·', { timeout: 10000 });
});

/* Wi-Fi: the camera reports a release as done even when it took nothing, e.g. without focus (camera test 2026-12-27) */
test('Wi-Fi: a release without a file does not count, the series goes on from the picture before', async ({ page }, info) => {
  const { cam, pics } = await turning(page, info);
  await series(page, cam, pics.slice(0, 1));
  cam.noPicture = true;
  cam.frame = pics[1].half;
  await page.waitForTimeout(700);
  cam.frame = pics[1];
  await expect(chip(page)).toContainText('1 taken, saving… · Wait, do not turn yet', { timeout: 10000 });
  await expect(page.locator('#panoJoin')).toBeHidden();
  await press(page, '#shoot'); // not before it is known what became of the last one
  await expect(chip(page)).toContainText('1 taken · No picture, probably no focus', { timeout: 20000 });
  await expect(page.locator('#msg')).toContainText('does not count');
  await page.waitForTimeout(1500);
  expect(posts(cam, '/api/shoot').length, 'no second try by itself at this place').toBe(2);
  cam.noPicture = false;
  await press(page, '#shoot');
  await expect(chip(page)).toContainText('2 taken ·', { timeout: 10000 });
  cam.frame = pics[2].half;
  await page.waitForTimeout(700);
  cam.frame = pics[2]; // the next one comes by itself again
  await expect(chip(page)).toContainText('3 taken ·', { timeout: 10000 });
  await press(page, '#panoJoin');
  await expect(page.locator('#viewer')).toBeVisible({ timeout: 10000 });
  const [join] = posts(cam, '/api/panorama').filter(l => l.body.shots);
  expect(join.body.shots.map(s => s.path)).toEqual(cam.card.slice(1).map(f => f.path));
  expect(join.body.shots.length).toBe(3);
});

test('Wi-Fi: a file that comes very late counts after all', async ({ page }, info) => {
  const cam = info.cam = await openApp(page, { saveDelayMs: 15500 });
  await start(page);
  await press(page, '#shoot');
  await expect(chip(page)).toContainText('No picture, probably no focus', { timeout: 20000 });
  await expect(chip(page)).toContainText('1 taken ·', { timeout: 10000 });
  await expect(chip(page)).not.toContainText('No picture');
});

/* Camera test 2026-12-29: an old Adobe RGB file (_C280118.JPG) sorts behind all other names */
test('Wi-Fi: an old file whose name sorts last does not stop the series', async ({ page }, info) => {
  const { cam, pics } = await turning(page, info, { saveDelayMs: 1500, // not in the list at the first look
    card: [{ dir: '/DCIM/100OLYMP', name: '_C280118.JPG', path: '/DCIM/100OLYMP/_C280118.JPG', size: 3000000, isdir: false, date: 23900, time: 32768 }] });
  await series(page, cam, pics.slice(0, 2));
  const asked = await page.evaluate(() => performance.getEntriesByType('resource').map(e => decodeURIComponent(e.name)).filter(u => u.includes('/api/newshot')));
  expect(asked.length).toBeGreaterThan(0);
  expect(asked.filter(u => u.includes('_C280118')), 'the name after the newest picture is asked, not after the last name').toEqual([]);
  await press(page, '#panoJoin');
  await expect(page.locator('#viewer')).toBeVisible({ timeout: 10000 });
  const [join] = posts(cam, '/api/panorama').filter(l => l.body.shots);
  expect(join.body.shots.map(s => s.path)).toEqual(cam.card.slice(2).map(f => f.path));
});

test('turned the wrong way: the arrow points along the series', async ({ page }, info) => {
  const cam = info.cam = await openApp(page), v = await views(page, 6, { steps: [0, 0.31, 0.62, 0.31, 0.75, 0.9].map(t => Math.round(t * W)) });
  await start(page);
  await series(page, cam, [v[0], Object.assign(v[2], { half: v[1] })]);
  cam.frame = v[3];
  await expect(chip(page)).toContainText('Wrong way, turn forward →', { timeout: 10000 });
  for (const t of [v[4], v[5]]) { cam.frame = t; await page.waitForTimeout(700); }
  await expect(chip(page)).toContainText('Keep turning →', { timeout: 10000 });
});

/* Wi-Fi cannot hold the focus (camera test 2026-12-28: 1.44 / 0.32 / 0.27 m in one series) */
const card = n => `/DCIM/100OLYMP/P${String(n).padStart(7, '0')}.JPG`; // 1 is from before the series
test('Wi-Fi: a jump of the focus is reported and the picture can be repeated', async ({ page }, info) => {
  const { cam, pics } = await turning(page, info, { focus: { [card(2)]: 1.44, [card(3)]: 0.32, [card(4)]: 1.38, [card(5)]: 0.4 } });
  await series(page, cam, pics.slice(0, 2));
  await expect(chip(page)).toContainText('2 taken · Focus jumped 1.4 m to 0.32 m', { timeout: 10000 });
  await expect(page.locator('#msg')).toContainText('sharpness will change');
  await press(page, '#panoUndo');
  await expect(chip(page)).toContainText('1 taken · Good, take the picture', { timeout: 10000 }); // time to choose the AF point
  await press(page, '#shoot');
  await expect.poll(() => cam.card.length, { timeout: 10000 }).toBe(4);
  await expect(chip(page)).toContainText('2 taken · Keep turning', { timeout: 10000 });
  cam.frame = pics[2].half;
  await page.waitForTimeout(700);
  cam.frame = pics[2];
  await expect(chip(page)).toContainText('3 taken · Focus jumped 1.4 m to 0.40 m', { timeout: 10000 });
  await press(page, '#panoJoin'); // only a warning
  await expect(page.locator('#viewer')).toBeVisible({ timeout: 10000 });
  const [join] = posts(cam, '/api/panorama').filter(l => l.body.shots);
  expect(join.body.shots.map(s => s.path)).toEqual([card(2), card(4), card(5)]);
});

test('Wi-Fi: changes of the focus that do not show stay silent, the series goes on by itself', async ({ page }, info) => {
  const { cam, pics } = await turning(page, info, { focus: { [card(2)]: 1.38, [card(3)]: 0.9, [card(4)]: Infinity } });
  const seen = [];
  await page.exposeFunction('seen', t => seen.push(t));
  await page.evaluate(() => new MutationObserver(() => window.seen(document.querySelector('#focusChipText').textContent + document.querySelector('#msg').textContent))
    .observe(document.body, { childList: true, characterData: true, subtree: true }));
  await series(page, cam, pics);
  await page.waitForTimeout(1000);
  expect(cam.log.filter(l => l.path === '/api/exif').length).toBe(3);
  expect(seen.filter(t => /ocus jumped/.test(t))).toEqual([]);
});

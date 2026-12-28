// Simulated E-M1 Capture server for browser tests: serves omcap/web/index.html and answers /api/* from a
// small in-memory camera (Wi-Fi, mode M, read/write). No Python server, no camera. Each test changes `cam`
// to set delays, failures or a lost connection, and reads `cam.log` to check which requests the page sent.
const fs = require('fs');
const path = require('path');

const HTML = fs.readFileSync(path.join(__dirname, '..', '..', 'omcap', 'web', 'index.html'));
const FRAME = fs.readFileSync(path.join(__dirname, 'fixtures', 'frame.jpg'));
const PANO = '<svg xmlns="http://www.w3.org/2000/svg" width="3000" height="900"><rect width="3000" height="900" fill="#467"/></svg>';
// copy of WIFI_FEATURES in omcap/server.py
const WIFI_FEATURES = ['liveview', 'lvsize', 'af_area', 'stages', 'scp', 'time_lapse', 'ae_bkt', 'movie',
  'long', 'playback', 'transfer', 'share_order', 'poweroff', 'focus_tone', 'star_af', 'power_zoom'];
// the part of USB_FEATURES the panorama flow needs
const USB_FEATURES = ['liveview', 'stages', 'scp', 'playback', 'focus_tone', 'star_af', 'mf_drive'];

function wifiProps() {
  return {
    takemode: { value: 'M', writable: true, enum: ['P', 'A', 'S', 'M', 'ART', 'iAuto', 'movie'] },
    shutspeedvalue: { value: '250', writable: true, enum: ['60', '125', '250', '500', '1000'] },
    focalvalue: { value: '4.0', writable: true, enum: ['2.8', '4.0', '5.6', '8.0'] },
    isospeedvalue: { value: '200', writable: true, enum: ['Auto', '200', '400', '800', '1600'] },
    wbvalue: { value: '0', writable: true, enum: ['0', '18', '20'] },
    expcomp: { value: '0.0', writable: true, enum: ['-1.0', '0.0', '+1.0'] },
  };
}

function newCam(over = {}) {
  return {
    connected: 'wifi',      // null: start screen; 'wifi': session open
    found: { wifi: true, usb: false },
    live: true,
    gone: false,            // Wi-Fi watchdog lost the camera; the page waits
    lost: false,            // server lost the session: every camera request answers 409
    props: wifiProps(),
    setDelayMs: 0,          // answer time of /api/set
    setFail: null,          // error text: /api/set answers 500 with it
    setConfirm: null,       // value the camera really took (e.g. the nearest step), else the requested one
    frame: FRAME,           // what the live view shows; a test "turns the camera" by changing it
    card: [],               // pictures on the card, oldest first (addShot)
    local: {},              // pictures on the computer: name -> {exif, gps}
    saveDelayMs: 0,         // time from a release until the card lists the picture
    shootFail: null,        // error text: /api/shoot takes no picture
    focus: null,            // focus distances (m) in the pictures on the card: path -> distance
    noPicture: false,       // Wi-Fi: the release is reported as done, but no picture comes
    pano: null,             // answer of GET /api/panorama while a panorama is joined
    panoFail: null,         // error text: joining ends with it
    clock: { auto: true, set_at: null, diff: null, error: null },  // the server sets the camera clock (USB)
    clockFail: null,        // error text: the option cannot be saved
    log: [],                // every request: {method, path, body}
    ...over,
  };
}

function state(cam) {
  return {
    stage: 0, busy: false, indexing: false, live: cam.live, lv_age: 0.1, lvqty: '0640x0480', gone: cam.gone,
    lvperf: null, job: {}, transfer: 'off', latest: null, play: false, card: null, transfer_error: null,
    hsl_auto: null, take: null, movie: null, lvinfo: null, mode_at: null, fast_n: 0, loupe: false,
    loupe_ratio: 5, loupe_x: null, loupe_y: null, loupe_owner: null, loupe_owner_live: false,
    power_zoom: null, power_zoom_gave_up: 0, star_af: {}, props_rev: cam.propsRev || 0, mcp_n: 0, mcp_log: [],
    clock: cam.clock,
  };
}

function addShot(cam) {
  const name = 'P' + String(cam.card.length + 1).padStart(7, '0') + '.JPG', dir = '/DCIM/100OLYMP';
  cam.card.push({ dir, name, path: dir + '/' + name, size: 3000000, isdir: false, date: 23963, time: 32768 + cam.card.length });
  return cam.card[cam.card.length - 1];
}

const json = (body, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(body) });
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function answer(cam, method, p, body, query) {
  if (p === '/') return { status: 200, contentType: 'text/html; charset=utf-8', body: HTML };
  if (p === '/api/app') return json({ app: 'omcap', version: 'test', allow_write: true });
  if (p === '/api/mcpwait') { await sleep(20000); return json({ mcp_n: 0 }); }
  if (p === '/api/connections') {
    if (cam.connectionsDelayMs) await sleep(cam.connectionsDelayMs);
    const c = cam.connected;
    return json(c ? { connected: c, wifi: c === 'wifi', usb: c === 'usb', names: {}, lan: false }
      : { connected: null, ...cam.found, names: { wifi: cam.found.wifi ? 'E-M1' : null, usb: null }, lan: false, stay_off: !!cam.stayOff });
  }
  if (p === '/api/savecfg') return json({ dir: '/tmp/captures', pattern: '' });
  if (p === '/api/local') return json([]);
  if (p === '/api/ai/status') return json({});
  if (p === '/api/ai/models') return json({ models: [], dir: '' });
  if (p === '/api/hsl/presets') return json({ presets: [], looks: [] });
  if (p === '/api/connect') { if (cam.connectDelayMs) await sleep(cam.connectDelayMs); cam.connected = body.type; cam.lost = false; cam.stayOff = false; return json({ ok: true }); }
  if (p === '/api/disconnect') { cam.connected = null; cam.stayOff = true; return json({ ok: true }); }
  if (p.startsWith('/captures/')) return { status: 200, contentType: 'image/svg+xml', body: PANO };
  if (p === '/api/exif' && query.get('name')) return json({ exif: (cam.local[query.get('name')] || {}).exif || null });
  if (p === '/api/gps') return json({ gps: (cam.local[query.get('name')] || {}).gps || null });
  if (!cam.connected || cam.lost) return json({ error: 'Not connected' }, 409);
  if (p === '/live.jpg') return cam.live ? { status: 200, contentType: 'image/jpeg', body: cam.frame } : { status: 204, body: '' };
  if (p === '/api/status') {
    return json({ type: cam.type || 'wifi', features: cam.features || WIFI_FEATURES, model: 'E-M1', host: '192.168.0.10', cgis: [],
      allow_write: true, om_workspace: false, open_apps: [], open_app: null, lan: false, usb_backend: null });
  }
  if (p === '/api/clock' && body && 'auto' in body) {
    if (cam.clockFail) return json({ error: cam.clockFail }, 502);
    cam.clock.auto = body.auto; return json({ ok: true, clock: cam.clock });
  }
  if (p === '/api/state') return json(state(cam));
  if (p === '/api/props') return json(cam.props);
  if (p === '/api/device') return json({ card: 8e9, battery: null });
  if (p === '/api/images') return json([...cam.card].reverse());
  if (p === '/api/exif') {  // picture on the card
    const d = cam.focus && cam.focus[query.get('path')];
    return json({ exif: { focal: 14, aperture: 3.5, ...(d === Infinity ? { focus_infinity: true } : d ? { focus_distance: d } : {}) } });
  }
  if (p === '/api/newshot') return json({ error: 'not found' }, 404);  // the page then reads the card list
  if (p === '/api/lastshot') {  // USB: the camera reports the file of a shot
    const last = cam.card[cam.card.length - 1];
    return json({ path: cam.type === 'usb' && last ? last.path : null, fast: null });
  }
  if (p === '/api/focushold') {  // server.focus_hold / focus_free: USB only
    if (cam.type !== 'usb') return json({ error: 'The focus can only be held over USB' }, 502);
    const f = cam.props.focusmode;
    if (body.on && f.value !== '1') { cam.heldFrom = f.value; f.value = '1'; }
    if (!body.on && cam.heldFrom) { f.value = cam.heldFrom; cam.heldFrom = null; }
    return json({ ok: true, held: !!cam.heldFrom });
  }
  if (p === '/api/shoot') {
    if (cam.shootFail) return json({ error: cam.shootFail }, 502);
    await sleep(100);
    if (cam.noPicture) return json({ ok: true });
    if (cam.saveDelayMs) setTimeout(() => addShot(cam), cam.saveDelayMs); else addShot(cam);
    return json({ ok: true });
  }
  if (p === '/api/panorama') {
    if (method === 'POST' && body.shots) {
      const n = body.shots.length, id = `PANO_20260101120000_${n}.jpg`;
      cam.local[id] = { exif: { mode: 2, shutter: '1/125', aperture: 5.6, iso: 200 }, gps: { lat: 10.5, lon: 20.25 } };
      cam.pano = { id, running: true, done: 0, total: 3 * n - 1, error: null, series: [{ id, names: body.shots.map(s => s.path), joined: false }] };
    } else if (method === 'GET' && cam.pano && cam.pano.running) {
      cam.pano.done += 2;
      if (cam.pano.done >= cam.pano.total) {
        Object.assign(cam.pano, { running: false, done: cam.pano.total, error: cam.panoFail, result: cam.panoFail ? null : cam.pano.id });
      }
    }
    const now = cam.pano || { id: null, running: false, done: 0, total: 0, error: null, series: [] };
    return json(method === 'POST' ? { ok: true, panorama: now } : now);
  }
  if (p === '/api/afarea') {  // Wi-Fi: one AF target in the camera's 9x9 grid (server.af_area, AF_GRID)
    if (method === 'POST') cam.field = body.field ?? cam.field;
    return json({ mode: 33025, field: cam.field ?? 41, modes: false, last_af: null,
      area: { x0: 29, x1: 611, y0: 51, y1: 429, w: 640, h: 480 } });
  }
  if (p === '/api/afframe') return json({ x: 135, y: 100, w: 370, h: 280, base_w: 640, base_h: 480 });
  if (p === '/api/set') {
    if (cam.setDelayMs) await sleep(cam.setDelayMs);
    if (cam.setFail) return json({ error: cam.setFail }, 502);  // server: CameraError -> 502
    const v = cam.setConfirm ?? body.value;
    if (cam.props[body.prop]) cam.props[body.prop].value = v;
    return json({ ok: true, value: v });
  }
  if (method === 'POST') return json({ ok: true });
  return json({});
}

async function useFake(page, over) {
  const cam = newCam(over);
  page.on('pageerror', e => (cam.errors = cam.errors || []).push(String(e)));
  await page.route('http://127.0.0.1:8765/**', async route => {
    const req = route.request(), u = new URL(req.url());
    let body = null;
    try { body = req.postData() ? JSON.parse(req.postData()) : null; } catch { body = req.postData(); }
    if (u.pathname !== '/api/mcpwait' && u.pathname !== '/live.jpg') cam.log.push({ method: req.method(), path: u.pathname, body });
    try { await route.fulfill(await answer(cam, req.method(), u.pathname, body, u.searchParams)); } catch { /* page closed */ }
  });
  return cam;
}

// a camera on USB: AF mode and MF drive, as far as the panorama flow needs them
const usbCam = () => ({ connected: 'usb', found: { wifi: false, usb: true }, type: 'usb', features: USB_FEATURES,
  props: { ...wifiProps(), focusmode: { value: '2', writable: true, enum: ['1', '2'] } } });

module.exports = { useFake, wifiProps, addShot, usbCam };

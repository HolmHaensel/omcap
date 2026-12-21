// Simulated E-M1 Capture server for browser tests: serves omcap/web/index.html and answers /api/* from a
// small in-memory camera (Wi-Fi, mode M, read/write). No Python server, no camera. Each test changes `cam`
// to set delays, failures or a lost connection, and reads `cam.log` to check which requests the page sent.
const fs = require('fs');
const path = require('path');

const HTML = fs.readFileSync(path.join(__dirname, '..', '..', 'omcap', 'web', 'index.html'));
const FRAME = fs.readFileSync(path.join(__dirname, 'fixtures', 'frame.jpg'));
// copy of WIFI_FEATURES in omcap/server.py
const WIFI_FEATURES = ['liveview', 'lvsize', 'af_area', 'stages', 'scp', 'time_lapse', 'ae_bkt', 'movie',
  'long', 'playback', 'transfer', 'share_order', 'poweroff', 'focus_tone', 'star_af', 'power_zoom'];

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
    power_zoom: null, power_zoom_gave_up: 0, star_af: {}, props_rev: 0, mcp_n: 0, mcp_log: [],
  };
}

const json = (body, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(body) });
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function answer(cam, method, p, body) {
  if (p === '/') return { status: 200, contentType: 'text/html; charset=utf-8', body: HTML };
  if (p === '/api/app') return json({ app: 'omcap', version: 'test', allow_write: true });
  if (p === '/api/mcpwait') { await sleep(20000); return json({ mcp_n: 0 }); }
  if (p === '/api/connections') {
    const c = cam.connected;
    return json(c ? { connected: c, wifi: c === 'wifi', usb: c === 'usb', names: {}, lan: false }
      : { connected: null, ...cam.found, names: { wifi: cam.found.wifi ? 'E-M1' : null, usb: null }, lan: false });
  }
  if (p === '/api/savecfg') return json({ dir: '/tmp/captures', pattern: '' });
  if (p === '/api/local') return json([]);
  if (p === '/api/ai/status') return json({});
  if (p === '/api/ai/models') return json({ models: [], dir: '' });
  if (p === '/api/hsl/presets') return json({ presets: [], looks: [] });
  if (p === '/api/connect') { cam.connected = body.type; cam.lost = false; return json({ ok: true }); }
  if (p === '/api/disconnect') { cam.connected = null; return json({ ok: true }); }
  if (!cam.connected || cam.lost) return json({ error: 'Not connected' }, 409);
  if (p === '/live.jpg') return cam.live ? { status: 200, contentType: 'image/jpeg', body: FRAME } : { status: 204, body: '' };
  if (p === '/api/status') {
    return json({ type: cam.type || 'wifi', features: WIFI_FEATURES, model: 'E-M1', host: '192.168.0.10', cgis: [],
      allow_write: true, om_workspace: false, open_apps: [], open_app: null, lan: false, usb_backend: null });
  }
  if (p === '/api/clock' && method === 'GET') return json({ diff: cam.clockDiff ?? null });
  if (p === '/api/state') return json(state(cam));
  if (p === '/api/props') return json(cam.props);
  if (p === '/api/device') return json({ card: 8e9, battery: null });
  if (p === '/api/images') return json([]);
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
    try { await route.fulfill(await answer(cam, req.method(), u.pathname, body)); } catch { /* page closed */ }
  });
  return cam;
}

module.exports = { useFake, wifiProps };

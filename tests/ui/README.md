# Browser tests (no camera)

Playwright runs the real page (`omcap/web/index.html`) in Chromium at 1280 px and 390 px. `fake.js` answers
`/api/*` like the server with a simulated Wi-Fi E-M1 in mode M, so delays, errors and a lost connection can be
set per test. CI: `.github/workflows/ui.yml` (not a required check).

```sh
cd tests/ui
npm ci
npx playwright install chromium
npx playwright test            # --headed to watch, --project=mobile-390 for one width
```

| Test | Checks |
|---|---|
| B02 pending/success | one request; no success message before the answer; the value the camera confirmed is shown |
| B03 failed/recovery | error shown, old value back, a second try works |
| B04 zoom/drag | 2× zooms, a drag pans without setting an AF target (a plain click does), no page scroll, 1× returns to fit |
| B06 responsive | no sideways scrolling; shutter, live view, Disconnect and a setting are on screen and not covered |
| B08 disconnect/reconnect | lost Wi-Fi shown and cleared; a lost session goes to the start screen without a reconnect loop; reconnecting reads the settings again |
| Panorama guide (`panorama.spec.js`) | only saved pictures count and are joined; a second press, a failed release and a picture taken on the body; progress in %; Star AF back after every way out; the viewer stops at the edge of the panorama and shows its shooting data and place |
| Panorama, whole way (`panorama.spec.js`) | over Wi-Fi and over USB: Star AF, three pictures while the live view turns, direction and overlap found, join, viewer, Star AF back; focus held and freed (USB); a failed join can be tried again |
| Panorama, automatic release (`panorama.spec.js`) | over Wi-Fi and over USB with near objects that move further (parallax): no picture while the view moves, one when it stands still in the right place, none twice, no self-timer; a failed release is not repeated |
| Keyboard, names and layout (`access.spec.js`) | over Wi-Fi and over USB: Playback, selection and AF target by keyboard, no key behind an overlay; Options; failed release; camera gone; Movie mode; Take picture on screen at 1280×720 to 1920×1080; Size and Auto keep their place |

Every test also fails on a JavaScript error in the page.

Found by B06 and fixed: at 390 px the invisible Star AF checkbox covered "Stop live view" when the toolbar scrolled sideways
(fonts decide whether it happens: seen on macOS, not on the Linux runner). The B06 check now guards against it.

Not covered yet: a visible pending state on a setting (the page has none), a request that never answers, theme
switching (no themes on main), the selector/return contract (design branch), USB vs Wi-Fi capability profiles outside the panorama.

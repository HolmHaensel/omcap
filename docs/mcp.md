# AI Photo Coach (MCP)

Let Claude or another AI assistant look at the live view and your last shot, suggest settings and, if you allow it, control the camera.

A [Model Context Protocol](https://modelcontextprotocol.io/) server lets Claude Desktop or Claude Code look at the
camera through the running E-M1 Capture app and coach or control it (USB and Wi-Fi). It only talks to the app on this
computer (`127.0.0.1`), never to the camera directly, and never exposes app quit or firmware operations.

Safety tiers (cumulative, opt-in via CLI flags; E-M1 Capture must also run with `--allow-write` for any write tier):

| Flag | Added tools | Safety rule |
|---|---|---|
| *(default)* | `camera_status`, `camera_settings`, `live_view_frame`, `list_card_images` (card, local `captures/`, Wi-Fi Share Order), `last_picture`; prompts `setup_for_scene`, `check_composition`, `critique_last_shot` | Read-only (no POST requests) `camera_settings` also gives `aperture_live` outside A/M (Wi-Fi live view only). |
| `--allow-write` | `camera_configure`, `camera_focus` (AF point/current, USB AF Area, USB Focus ring (MF) steps, USB Auto Star AF, USB Zoom AF), `live_view` (start/stop/size), `playback` (Playback, download, HSL, AI Denoise/Upscale, open in the chosen editor), `app_control` (connect/disconnect/Wi-Fi Turn off camera/USB refresh/transfer/save config) | No shutter release, no card erase; `camera_configure` defaults to `apply=false`; `camera_focus` (AF, AF point, AF Area, MF, Star AF start, Zoom AF on/move), `live_view` start, Playback enter/exit, `connect`, `disconnect`, `refresh` and `poweroff` require `confirm=true`; computer-side actions (download, HSL, AI Denoise/Upscale, open in the chosen editor, transfer, save config) run at once |
| `--allow-shutter` *(needs `--allow-write`)* | `camera_shoot` (single shot + optional self-timer, Press halfway, BULB/LIVE TIME/LIVECOMP in M, Time lapse shooting, AE BKT, movie, `stop_job` also ends a started BULB/LIVE TIME/LIVECOMP, not a merely prepared LIVECOMP) | Dry-run plan by default; capture starts only with `confirm=true` after your yes; stop actions run immediately |
| `--allow-erase` *(needs `--allow-write`)* | `card_erase` (USB card erase, Wi-Fi Reset Share Order) | Dry-run lists exact files; executes only with `confirm=true` after your yes |

- **Just say it:** with `--allow-write`, any wish in words – "set it up right for now", "aurora", "a warm Wes Anderson
  look", "it is too dark" – becomes a settings plan from what the camera offers in this mode (pro M-mode
  thinking, fixed ISO and WB, checked again on the live view); what only the body can set is named as a step.
  It first tells you whether this works with the attached lens, with a compromise, or better with another lens
  (from your `--lenses` bag).

Start E-M1 Capture first. Claude Code (read-only):

```sh
claude mcp add em1-capture -- /path/to/omcap/.venv/bin/em1-capture-mcp
```

Claude Desktop: add to `~/Library/Application Support/Claude/claude_desktop_config.json` and restart it:

```json
{"mcpServers": {"em1-capture": {"command": "/path/to/omcap/.venv/bin/em1-capture-mcp",
                                "args": ["--lenses", "M.12-40mm F2.8, M.45mm F1.8"]}}}
```

Add `"--allow-write"` (and optionally `"--allow-shutter"` / `"--allow-erase"`) to `args` to unlock the corresponding
safety tier. Other port: `--url http://127.0.0.1:8766` (or `OMCAP_URL`); your lenses: `--lenses` (or `OMCAP_LENSES`).

## Measured feedback with photographi-mcp (optional)

[prasadabhishek/photographi-mcp](https://github.com/prasadabhishek/photographi-mcp) (MIT) measures sharpness, focus,
exposure, noise and composition of local photos. Add it as a second MCP server next to `em1-capture-mcp`; omcap does not
bundle it (it needs Python 3.10+, OpenCV and onnxruntime).

```
claude mcp add photographi -e PHOTOGRAPHI_TELEMETRY_DISABLED=1 -- uvx photographi-mcp
```

`PHOTOGRAPHI_TELEMETRY_DISABLED=1` matters: by default it sends usage statistics (image counts, scores, camera and lens
models, OS) to its author's server. It does not send the pictures.

It reads files on the computer, so switch on "Copy to computer". `last_picture` then returns `local_file`, and the
`critique_last_shot` prompt uses `analyze_photo` on it. Its culling tools move files; the coach does not use them.

## Aurora, night sky and night series (workflows)

- Prompt `aurora_session`: tripod session step by step (settings, Star AF, lights as a time lapse series, darks with
  the lens cap on, optional flats), then `astro_session(action='stack')`. Frames are sorted into
  `astro_<time>/lights|darks|flats|biases` in the save folder while "Copy to computer" is on (or USB without a card).
  Stacking calls [Siril](https://siril.org) (`siril-cli`, macOS/Linux/Windows) with a generated script, or
  DeepSkyStacker's `DeepSkyStackerCL` on Windows. Moving aurora blurs in a stack: take it from the best single frame.
- Prompt `night_series`: handheld RAW burst, merged on the computer with
  [Handheld Multi-Frame Super-Resolution](https://github.com/Jamy-L/Handheld-Multi-Frame-Super-Resolution) (MIT; DNG input).
- `python3 -m omcap.stacking SESSION [--tool siril|dss] [--script-only]` stacks a session folder by hand.

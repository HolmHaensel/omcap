# Looks & HSL and AI Denoise

Both tools run on your own computer, on ORF or JPG files. Nothing is uploaded.

### Looks & HSL color profiles

![Looks & HSL in the viewer: look cards, intensity and a before/after divider](../design/screenshots/looks-and-hsl.jpg)

![The 12-sector HSL color wheel with hue, saturation and lightness](../design/screenshots/hsl-color-wheel.jpg)

![Film and B&W looks: filter pills, the B&W Dramatic look and the Contrast, Fade and Grain sliders, before/after divider](../design/screenshots/film-looks-bw.jpg)

*Looks & HSL beside the picture, with the synced before/after divider, the 12-sector color wheel and the film and B&W looks with Contrast, Fade and Grain (browser view on an ORF file, no camera connected).*

Modelled on the PEN-F front-dial COLOR mode (12 sectors, hue/saturation/lightness −7…+7, three profile slots),
applied on the computer to ORF or JPG files. In the app (browser-tested without camera 2026-12-06): **HSL** in the single-frame view of Playback
or under **On the computer** opens the Looks & HSL color wheel editor directly beside the picture with a synced before/after divider (`COLOR1–3` slots and own looks are stored by the app on the computer, not in the camera). On the command line
(needs `pip install ".[film]"`):

```sh
python -m omcap.hsl IMG.ORF --profile "Teal & orange" --out out/hsl --sheet
python -m omcap.hsl IMG.JPG --profile my_profile.json
```

ORF gives a 16-bit TIFF, JPG a JPEG, always in `--out` (default `out/hsl/`). `--sheet` adds a before/after sheet and
a color wheel chart. Presets: `omcap/data/hsl_presets.json`. Sector angles and gains are approximations, not the
camera's values.

### AI Denoise & Upscale

![AI Denoise & Upscale panel with strength presets 50, 75 and 100 and a before/after divider](../design/screenshots/ai-denoise.jpg)

**RAW AI denoising that runs completely on your own computer.** No upload, no account, no subscription, free and
open source. The only network access is the optional one-time model download.

- **ORF: denoised on the Bayer sensor data** with the [RawNIND](https://arxiv.org/abs/2501.08924) model, the same one
  as darktable's raw denoise. Strength blends original and result (100 = full effect).
- **JPG: DRUNet** ([cszn/DPIR](https://github.com/cszn/DPIR)), strength follows the ISO and a measured E-M1 Mark I noise
  profile (`omcap/data/em1_noise_profile.json`, from darktable, GPL-3.0). **2×/4× upscale** with SPAN.

**Speed** – one E-M1 ORF (16 MP, ISO 1600, strength 75), Apple M5 with 32 GB, macOS 27.2, command line, median of
three runs (2026-12-07). RAW denoise runs on the CPU, upscale uses CoreML:

| | Time | Peak memory |
|---|---|---|
| RAW denoise (4640×3472) | 9 s | about 1.9 GB |
| RAW denoise + 2× upscale (9280×6944) | 43 s | about 4.7 GB |

**Quality:** on our ISO 1600 test shot RAW denoise removes clearly more noise than DRUNet and keeps the detail. That is
one picture judged by eye; there is no side-by-side test with Lightroom, DxO PureRAW or Topaz. A JPG with DRUNet
takes about 80 s (one run). Not measured: other Macs, Windows.

In the app (browser-tested without camera 2026-12-07):
**AI Denoise** in the single-frame view of Playback opens the side panel with a synced before/after divider. Results
are saved only to `out/ai/` (originals stay untouched); output size is capped at 70 MP (2× on a full 16 MP E-M1 shot is about 64 MP; 4× is refused),
and 16-bit TIFF export is RAW-only.

Models (`pip install ".[ai]"`): the AI panel offers a **Download models** button (about 190 MB, only on
click, with a progress bar). It fetches `rawnind_bayer.onnx` from
[darktable-ai](https://github.com/darktable-org/darktable-ai) (GPL-3.0) and the community ONNX exports
[`drunet_color.onnx`](https://huggingface.co/synthscript/drunet-color-onnx) (SHA-256 `2ae3ab5e…`) and `span_x2.onnx`
([2x-spanx2-ch48](https://huggingface.co/notaneimu/onnx-image-models), SHA-256 `7856a538…`) and keeps a file only if size and
SHA-256 match. Or place self-verified `drunet_color.onnx` (from upstream
[cszn/DPIR](https://github.com/cszn/DPIR), MIT) and/or `span_x2.onnx` (from upstream
[hongyuanyu/SPAN](https://github.com/hongyuanyu/SPAN), Apache-2.0) in `out/ai_models/` (or set `OMCAP_AI_MODELS`).
Because ONNX files are loaded directly by `onnxruntime`, only use weights you exported or verified yourself
(e.g. `shasum -a 256 out/ai_models/*.onnx`). Without ONNX weights, built-in NumPy/Pillow fallbacks run out of the box.
On the command line:

```sh
python -m omcap.ai captures/IMG.ORF --strength 75 --scale 2 --tiff --out out/ai
```

### Time-lapse movie with deflicker

Turns an interval series into an H.264 MP4 on your computer: 720p, 1080p or 4K (16:9 centre crop), 24–60 fps.
Frames can be JPG, PNG, TIFF or ORF (ORF needs `rawpy`). Needs [`ffmpeg`](https://ffmpeg.org) (macOS: `brew install ffmpeg`).

**Deflicker** removes brightness jumps between frames (exposure steps in A or P mode, flickering light): each frame's
colour histogram is matched to the mean histogram of its neighbours (`--window`, default 15 frames), so slow changes
such as sunset or dusk stay. Method after [simple-deflicker](https://github.com/struffel/simple-deflicker), re-implemented
here with NumPy.

```sh
python -m omcap.timelapse captures/*.JPG -o out/timelapse/clip.mp4 --fps 25 --size 1080p
python -m omcap.timelapse captures/ --size 4k --window 25
python -m omcap.timelapse captures/*.ORF --no-deflicker
```

In the app the server offers `POST /api/timelapse` (`names`, `fps`, `size`, `deflicker`, `window`) and
`GET /api/timelapse/status`; the page has no button for it yet.

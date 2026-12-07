"""Optional AI model files for Denoise and Upscale (REQ-F58): the list of known models and a safe downloader.

Nothing is downloaded by itself. The app offers the download in the AI panel and only starts it when the user
clicks. Every file is written to `<name>.part`, its SHA-256 and size are checked against the values pinned below,
and only then it gets its real name. A file whose hash does not match is deleted. The files are community ONNX
exports of the original open-source models (reported by the maintainer, hashes verified on this computer 2026-12-03).
"""
import hashlib
import os
import shutil
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile

MODELS = (
    {
        "id": "rawnind",
        "file": "rawnind_bayer.onnx",
        "label": "RawNIND (RAW Denoise)",
        # a zip (.dtmodel) from darktable; size and SHA-256 are those of the zip, only `member` is kept
        "url": "https://github.com/darktable-org/darktable-ai/releases/download/release-5.6.0/rawdenoise-nind.dtmodel",
        "sha256": "d71b5f1e727c85a359e6f74dca9e2016c9d8fc3e2f7ac3e9b347d80ceca969af",
        "size": 57700134,
        "member": "model_bayer.onnx",
        "license": "GPL-3.0 (darktable-ai, RawNIND)",
    },
    {
        "id": "drunet",
        "file": "drunet_color.onnx",
        "label": "DRUNet colour (Denoise)",
        "url": "https://huggingface.co/synthscript/drunet-color-onnx/resolve/main/drunet_color.onnx",
        "sha256": "2ae3ab5eb15daac2ee79be984d584b908ce7f0f60b27be87d005f728c2aa0087",
        "size": 130589232,
        "license": "MIT (cszn/DPIR)",
    },
    {
        "id": "span",
        "file": "span_x2.onnx",
        "label": "SPAN x2 (Upscale)",
        "url": "https://huggingface.co/notaneimu/onnx-image-models/resolve/main/2x-spanx2-ch48.onnx",
        "sha256": "7856a5386629b8e46cbf8a75b3446ed1ba20338c91d92d2ec961b0414b8d2d3a",
        "size": 1659067,
        "license": "Apache-2.0 (hongyuanyu/SPAN)",
    },
)

_lock = threading.Lock()
_state = {}        # id -> {"state": idle|downloading|done|error|cancelled, "done": bytes, "total": bytes, "error": str}
_cancel = threading.Event()
_worker = None


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    """Follow redirects (Hugging Face serves files from a CDN) but never to anything except https."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            raise urllib.error.URLError("redirect to a non-https address refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _by_id(model_id):
    for m in MODELS:
        if m["id"] == model_id:
            return m
    raise ValueError("unknown model: %r" % (model_id,))


def _installed(m, dirs):
    return any(os.path.isfile(os.path.join(d, m["file"])) for d in dirs if d)


def listing(dirs):
    """Models with `installed` and the current download state, for the AI panel."""
    out = []
    with _lock:
        for m in MODELS:
            st = dict(_state.get(m["id"]) or {})
            inst = _installed(m, dirs)
            out.append({
                "id": m["id"], "file": m["file"], "label": m["label"], "license": m["license"],
                "size": m["size"], "installed": inst,
                "state": "done" if inst and st.get("state") != "downloading" else st.get("state", "idle"),
                "done": st.get("done", 0), "total": st.get("total", m["size"]), "error": st.get("error"),
            })
    return out


def _set(model_id, **kw):
    with _lock:
        _state.setdefault(model_id, {}).update(kw)


def _extract(archive, member, final):
    """Write the one file called `member` from the verified zip to `final` (no paths from the zip are used)."""
    tmp = final + ".unzip"
    try:
        with zipfile.ZipFile(archive) as z:
            found = [n for n in z.namelist() if n.rsplit("/", 1)[-1] == member]
            if len(found) != 1:
                raise ValueError("model file is missing in the download")
            with z.open(found[0]) as src, open(tmp, "wb") as dst:
                shutil.copyfileobj(src, dst)
        os.replace(tmp, final)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def fetch(m, dest_dir, allow_insecure=False):
    """Download one model into dest_dir (blocking). Raises on a size or hash mismatch; leaves no partial file."""
    if not allow_insecure and urllib.parse.urlsplit(m["url"]).scheme != "https":
        raise ValueError("model URL must be https")
    os.makedirs(dest_dir, exist_ok=True)
    final = os.path.join(dest_dir, m["file"])
    part = final + ".part"
    _set(m["id"], state="downloading", done=0, total=m["size"], error=None)
    h = hashlib.sha256()
    opener = urllib.request.build_opener(_HttpsOnly())
    req = urllib.request.Request(m["url"], headers={"User-Agent": "omcap"})
    try:
        with opener.open(req, timeout=30) as r, open(part, "wb") as f:
            while True:
                if _cancel.is_set():
                    raise InterruptedError("cancelled")
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                got = os.fstat(f.fileno()).st_size
                if got > m["size"]:
                    raise ValueError("download is larger than expected")
                _set(m["id"], done=got)
        if os.path.getsize(part) != m["size"]:
            raise ValueError("download has the wrong size")
        if h.hexdigest() != m["sha256"]:
            raise ValueError("SHA-256 does not match the pinned value, file deleted")
        if m.get("member"):
            _extract(part, m["member"], final)
        else:
            os.replace(part, final)
        _set(m["id"], state="done", done=m["size"], error=None)
    except InterruptedError:
        _set(m["id"], state="cancelled", error=None)
        raise
    except Exception as e:
        _set(m["id"], state="error", error=str(e)[:200])
        raise
    finally:
        if os.path.exists(part):
            os.remove(part)


def start(model_ids, dest_dir, dirs):
    """Start downloading the missing models among model_ids in the background (one download run at a time)."""
    global _worker
    todo = [_by_id(i) for i in model_ids]
    todo = [m for m in todo if not _installed(m, dirs)]
    with _lock:
        if _worker is not None and _worker.is_alive():
            raise ValueError("a download is already running")
        _cancel.clear()
        for m in todo:
            _state[m["id"]] = {"state": "downloading", "done": 0, "total": m["size"], "error": None}

        def run():
            for m in todo:
                try:
                    fetch(m, dest_dir)
                except InterruptedError:
                    for rest in todo:
                        if _state.get(rest["id"], {}).get("state") == "downloading":
                            _set(rest["id"], state="cancelled")
                    break
                except Exception:
                    continue   # state already holds the error; the next model is independent
        _worker = threading.Thread(target=run, name="omcap-model-download", daemon=True)
        _worker.start()


def cancel():
    _cancel.set()

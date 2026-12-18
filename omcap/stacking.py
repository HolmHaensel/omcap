"""Astro / aurora / night sessions: frames sorted into lights, darks, flats and biases, then stacked by an external stacker.

omcap only takes and sorts the pictures; the stacking is done by a program the user installs:
  - Siril (siril-cli, macOS/Linux/Windows, GPL): called with a generated script, no code taken from it.
  - DeepSkyStacker (DeepSkyStackerCL.exe, Windows, BSD-3-Clause): called with a generated file list.

Session layout (in the save folder):  astro_<time>/lights, darks, flats, biases  ->  astro_<time>/result.*
Aurora: the moving aurora blurs in a stack; stack the sky/foreground and take the aurora from the best single light.
"""
import glob
import os
import shutil
import subprocess
import sys

KINDS = ("lights", "darks", "flats", "biases")
RAW_EXTS = (".orf", ".ors", ".dng")
IMG_EXTS = RAW_EXTS + (".jpg", ".jpeg", ".tif", ".tiff", ".fit", ".fits")
SIRIL_CANDIDATES = (
    "siril-cli",
    "/Applications/Siril.app/Contents/MacOS/siril-cli",
    r"C:\Program Files\Siril\bin\siril-cli.exe",
)
DSS_CANDIDATES = (
    "DeepSkyStackerCL",
    r"C:\Program Files\DeepSkyStacker (64 bit)\DeepSkyStackerCL.exe",
    r"C:\Program Files\DeepSkyStacker\DeepSkyStackerCL.exe",
)


def session_dirs(root):
    return {k: os.path.join(root, k) for k in KINDS}


def make_session(root):
    for d in session_dirs(root).values():
        os.makedirs(d, exist_ok=True)
    return root


def frames(root, kind):
    """Pictures of one kind; RAW preferred when a shot exists as RAW and JPG."""
    files = sorted(p for p in glob.glob(os.path.join(root, kind, "*")) if p.lower().endswith(IMG_EXTS))
    raw = [p for p in files if p.lower().endswith(RAW_EXTS)]
    return raw or files


def counts(root):
    return {k: len(frames(root, k)) for k in KINDS}


def _which(cands):
    for c in cands:
        p = shutil.which(c) or (c if os.path.isfile(c) else None)
        if p:
            return p
    return None


def stackers():
    return {"siril": _which(SIRIL_CANDIDATES), "dss": _which(DSS_CANDIDATES)}


def siril_script(root):
    """Siril 1.2 script for one-shot-colour frames: masters from darks/flats/biases if present, then calibrate,
    register and stack the lights (sigma clipping). Result: root/result.fit (and .tif)."""
    c = counts(root)
    if c["lights"] < 2:
        raise ValueError("At least 2 lights are needed")
    s = ["requires 1.2.0", "setext fit"]
    if c["biases"]:
        s += ["cd biases", "convert bias -out=../process", "cd ../process",
              "stack bias rej 3 3 -nonorm -out=master_bias", "cd .."]
    if c["darks"]:
        s += ["cd darks", "convert dark -out=../process", "cd ../process",
              "stack dark rej 3 3 -nonorm -out=master_dark", "cd .."]
    if c["flats"]:
        s += ["cd flats", "convert flat -out=../process", "cd ../process"]
        if c["biases"]:
            s += ["calibrate flat -bias=master_bias", "stack pp_flat rej 3 3 -norm=mul -out=master_flat"]
        else:
            s += ["stack flat rej 3 3 -norm=mul -out=master_flat"]
        s += ["cd .."]
    s += ["cd lights", "convert light -out=../process", "cd ../process"]
    cal = []
    if c["darks"]:
        cal += ["-dark=master_dark", "-cc=dark"]
    elif c["biases"]:
        cal += ["-bias=master_bias"]
    if c["flats"]:
        cal += ["-flat=master_flat"]
    s += ["calibrate light %s -cfa -equalize_cfa -debayer" % " ".join(cal),
          "register pp_light",
          "stack r_pp_light rej 3 3 -norm=addscale -output_norm -rgb_equal -out=../result",
          "load ../result", "savetif ../result", "close"]
    return "\n".join(s) + "\n"


def dss_filelist(root):
    """DeepSkyStacker file list (tab separated)."""
    c = counts(root)
    if c["lights"] < 2:
        raise ValueError("At least 2 lights are needed")
    names = {"lights": "light", "darks": "dark", "flats": "flat", "biases": "offset"}
    rows = ["DSS file list", "CHECKED\tTYPE\tFILE"]
    for kind in KINDS:
        rows += ["1\t%s\t%s" % (names[kind], os.path.abspath(p)) for p in frames(root, kind)]
    return "\r\n".join(rows) + "\r\n"


def stack(root, tool=None, timeout=6 * 3600):
    """Stack the session with Siril (default) or DSS. Returns the result path."""
    found = stackers()
    tool = tool or ("siril" if found["siril"] else "dss" if found["dss"] else None)
    if tool not in ("siril", "dss") or not found.get(tool):
        raise RuntimeError("No stacker found: install Siril (siril.org) or, on Windows, DeepSkyStacker")
    if tool == "siril":
        script = os.path.join(root, "omcap_stack.ssf")
        with open(script, "w") as f:
            f.write(siril_script(root))
        cmd = [found["siril"], "-d", root, "-s", script]
        result = os.path.join(root, "result.tif")
    else:
        lst = os.path.join(root, "omcap_filelist.txt")
        with open(lst, "w", newline="") as f:
            f.write(dss_filelist(root))
        result = os.path.join(root, "result.tif")
        cmd = [found["dss"], "/r", "/S", "/O:" + result, lst]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0 or not os.path.exists(result):
        tail = (r.stderr or r.stdout or "").strip().splitlines()[-5:]
        raise RuntimeError("%s failed (%s): %s" % (tool, r.returncode, " | ".join(tail)))
    return result


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(description="Stack an omcap astro session folder with Siril or DeepSkyStacker.")
    p.add_argument("session", help="folder with lights/ darks/ flats/ biases/")
    p.add_argument("--tool", choices=("siril", "dss"))
    p.add_argument("--script-only", action="store_true", help="only print the Siril script")
    a = p.parse_args(argv)
    if a.script_only:
        sys.stdout.write(siril_script(a.session))
        return
    print(stack(a.session, a.tool))


if __name__ == "__main__":
    main()

"""Shared display names for Partial Color and Color Creator rings (REQ-F42, REQ-F74).

Kept separate from usb_camera.py so mcp_server.py never imports camera/USB modules (REQ-F35).
"""

# Keep in step with the val.colorphase.step* entries of I18N in omcap/web/index.html (the page uses those).
COLORPHASE_NAMES = {
    "step0": "Yellow", "step1": "Amber", "step2": "Orange", "step3": "Red",
    "step4": "Crimson", "step5": "Pink", "step6": "Magenta", "step7": "Purple",
    "step8": "Violet", "step9": "Blue", "step10": "Azure", "step11": "Sky blue",
    "step12": "Cyan", "step13": "Turquoise", "step14": "Spring green", "step15": "Green",
    "step16": "Lime", "step17": "Yellow-green",
}
CC_HUE_NAMES = {str(i): "Hue %d" % i for i in range(30)}
CC_SAT_NAMES = {str(s): ("±0" if s == 0 else "%+d" % s) for s in range(-4, 4)}

"""Battery voltage and state-of-charge model for USB property d0de (REQ-F19).

On bodies that expose the battery-voltage ADC sum (4 samples of channel 4) through
read-only PTP property 0xd0de, this module converts raw counts to pack voltage and
a smoothed percentage via a piecewise 2S Li-ion discharge curve.

Smoothing algorithm (median of 5 samples, exponential moving average, and 1 %
hysteresis on the displayed integer) follows fenykl's main_batt.c
(https://github.com/atx/fenykl, sdk/projects/main/main_batt.c, MIT licence).

Calibration (body 2, 4 multimeter rest points, 2026-12-16):
  V ~= d0de * 0.002445  (zero offset)
  0 % ~= 7.0 V (d0de ~= 2860), 100 % ~= 8.7 V (d0de ~= 3590)

No load correction in v1: voltage sags under live view, movie recording, and shooting.
On stock firmware (where d0de is outside 2400..3800 or unstable), returns None.
"""

D0DE_MIN = 2400
D0DE_MAX = 3800
MAX_STEP = 120        # max count jump between consecutive reads (~0.29 V) to count as stable
MIN_STABLE = 2        # consecutive stable reads in range before reporting a value
VOLTS_PER_COUNT = 0.002445

MEDIAN_WIN = 5
EMA_FRAC = 4          # fixed-point fractional bits for EMA (as in fenykl main_batt.c)
EMA_SHIFT = 2         # alpha = 1 / 4
HYST_PERMILLE = 10    # 1.0 % hysteresis on the displayed integer

# Piecewise 2S Li-ion discharge curve: (pack_mv, permille [0..1000]).
# Generic Li-ion open-circuit shape (plateau 7.5..8.0 V, steep knee below 7.4 V)
# anchored to the observed BLN-1 pack range 7.00 V (0 %) .. 8.70 V (100 %).
PACK_CURVE = (
    (7000, 0),
    (7200, 50),
    (7400, 100),
    (7520, 200),
    (7600, 300),
    (7680, 400),
    (7780, 500),
    (7900, 600),
    (8040, 700),
    (8200, 800),
    (8420, 900),
    (8700, 1000),
)


def counts_from_d0de(raw):
    """Return integer d0de counts if in the plausible voltage range, else None."""
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return None
    if D0DE_MIN <= val <= D0DE_MAX:
        return val
    return None


def volts_from_counts(counts):
    """Pack voltage in Volts from raw d0de counts (sum of 4 ADC ch-4 samples)."""
    return counts * VOLTS_PER_COUNT


def soc_permille(pack_mv):
    """Piecewise-linear 2S Li-ion state of charge in permille (0..1000)."""
    if pack_mv <= PACK_CURVE[0][0]:
        return PACK_CURVE[0][1]
    for i in range(1, len(PACK_CURVE)):
        hi_mv, hi_pm = PACK_CURVE[i]
        if pack_mv < hi_mv:
            lo_mv, lo_pm = PACK_CURVE[i - 1]
            return lo_pm + int((pack_mv - lo_mv) * (hi_pm - lo_pm) / (hi_mv - lo_mv))
    return PACK_CURVE[-1][1]


class BatteryModel:
    """Stateful smoother & safe patch detector for USB d0de battery readings."""

    def __init__(self, min_stable=MIN_STABLE):
        self.min_stable = max(1, int(min_stable))
        self.reset()

    def reset(self):
        self._win = []
        self._next = 0
        self._ema = 0
        self._shown = None
        self._last_raw = None
        self._stable = 0
        self.confirmed = False
        self.volts = None

    def _median(self):
        s = sorted(self._win)
        return s[len(s) // 2]

    def add(self, raw):
        """Ingest one raw d0de reading; return {'pct': int, 'volts': float} or None.

        Returns None on out-of-range readings (stock firmware) or until min_stable
        consecutive plausible readings within MAX_STEP have been observed.
        """
        counts = counts_from_d0de(raw)
        if counts is None:
            self._stable = 0
            self._last_raw = None
            return None

        if not self.confirmed:
            if self._last_raw is not None and abs(counts - self._last_raw) <= MAX_STEP:
                self._stable += 1
            else:
                self._stable = 1
            self._last_raw = counts
            if self._stable < self.min_stable:
                return None
            self.confirmed = True
        else:
            self._last_raw = counts

        if len(self._win) < MEDIAN_WIN:
            self._win.append(counts)
        else:
            self._win[self._next] = counts
        self._next = (self._next + 1) % MEDIAN_WIN

        m = self._median() << EMA_FRAC
        if self._shown is None:
            self._ema = m
        elif m >= self._ema:
            self._ema += (m - self._ema) >> EMA_SHIFT
        else:
            self._ema -= (self._ema - m) >> EMA_SHIFT

        ema_counts = self._ema / (1 << EMA_FRAC)
        self.volts = volts_from_counts(ema_counts)
        pack_mv = round(self.volts * 1000.0)
        permille = soc_permille(pack_mv)

        if self._shown is None:
            self._shown = (permille + 5) // 10
        else:
            at = self._shown * 10
            if permille > at + HYST_PERMILLE or permille + HYST_PERMILLE < at:
                self._shown = (permille + 5) // 10

        return {"pct": self._shown, "volts": round(self.volts, 2)}

"""Compile the control core for the host and wrap it for the tests.

The core is the device's own source (core/fanctl.c), compiled with warnings
as errors.  Sim steps it against a simple model of the four buck converters.
"""

from __future__ import annotations

import importlib.util
import pathlib
import re
import tempfile

import cffi

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
CORE = ROOT / "firmware-mcu" / "core"


def _build():
    header = (CORE / "fanctl.h").read_text()
    constants = {k: int(v, 0) for k, v in re.findall(r"^#define (FANCTL_\w+) (0x[0-9A-Fa-f]+|\d+)\b", header, re.M)}
    cdef = re.sub(r"^\s*#.*$", "", header, flags=re.M)
    cdef = re.sub(r"//.*$", "", cdef, flags=re.M)
    cdef = cdef.replace("[FANCTL_CHANNELS]", f"[{constants['FANCTL_CHANNELS']}]")
    ffi = cffi.FFI()
    ffi.cdef(cdef)
    ffi.set_source("_fanctl", '#include "fanctl.h"', sources=[str(CORE / "fanctl.c")], include_dirs=[str(CORE)],
                   extra_compile_args=["-std=c11", "-Wall", "-Wextra", "-Werror", "-Wconversion", "-Wshadow", "-O1"])
    (ROOT / "tmp").mkdir(exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="fanctl-", dir=str(ROOT / "tmp"))
    ffi.compile(tmpdir=tmp)
    spec = importlib.util.spec_from_file_location("_fanctl", next(pathlib.Path(tmp).glob("_fanctl*.so")))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ffi, module.lib, constants


FFI, LIB, K = _build()

# The board, as in the design document.
L, DCR = 68e-6, 0.29 + 0.05  # the inductor, plus the switch
C, ESR = 110e-6, 0.26  # the electrolytic and the ceramic, and the electrolytic's resistance
SHUNT = 0.47
STEP = 20e-6  # one switching period at 50 kHz
SCAN = 3  # an ADC scan every third period, about 16 kHz


class Channel:
    """An averaged model of one buck converter and its fan."""

    def __init__(self, load_ohm: float | None):
        self.load = load_ohm  # None: nothing plugged in
        self.jumper = False  # no voltage board, and a jumper cap in its slot
        self.short_to_ground = False  # fan + shorted to board ground, past the shunt
        self.short_ohm = 0.05  # that short's resistance
        self.peak_i_l = 0.0
        self.i_l = 0.0
        self.v_c = 0.0
        self.i_fan = 0.0
        self.v_node = 0.0
        self.peak_v = 0.0

    def step(self, duty: float, vin: float) -> None:
        if self.jumper:
            self.i_l, self.v_c, self.v_node = 0.0, vin, vin
            self.i_fan = 0.0 if self.load is None else vin / (self.load + SHUNT)
            return
        # What hangs on the output, in ohms; the shunt sees the current only
        # if it returns through the fan's ground pin.
        if self.short_to_ground:
            r_out, through_shunt = self.short_ohm, False
        elif self.load is None:
            r_out, through_shunt = None, False
        else:
            r_out, through_shunt = self.load + SHUNT, True
        di = (min(duty, 1.0) * vin - self.v_node - self.i_l * DCR) / L * STEP
        self.i_l = max(0.0, self.i_l + di)  # the diode: no reverse current
        self.peak_i_l = max(self.peak_i_l, self.i_l)
        # The output node: the capacitor behind its resistance, feeding r_out.
        if r_out is None:
            self.v_node, i_out = self.v_c + ESR * self.i_l, 0.0
        else:
            self.v_node = (self.v_c + ESR * self.i_l) / (1 + ESR / r_out)
            i_out = self.v_node / r_out
        self.v_c = max(0.0, self.v_c + (self.i_l - i_out) / C * STEP)
        i_shunt = i_out if through_shunt else 0.0
        self.i_fan = i_shunt
        self.peak_v = max(self.peak_v, self.v_fan)

    @property
    def v_fan(self) -> float:
        return self.v_node - self.i_fan * SHUNT


def adc(volts: float) -> int:
    return max(0, min(4095, round(volts / 3.3 * 4096)))


class Sim:
    """The core, four converters, and the host's view of the registers."""

    def __init__(self, loads=(20.0, 20.0, 20.0, 20.0), vin=12.0, watchdog_reset=False):
        self.f = FFI.new("fanctl_t *")
        LIB.fanctl_init(self.f, watchdog_reset)
        self.ch = [Channel(r) for r in loads]
        self.vin = vin
        self.fitted = [True] * 4  # a voltage board in each slot
        self.duty = [0] * 4
        self.ms = 0
        self.off_at_us = None  # when fanctl_fast() last switched a channel off

    def run(self, ms: int) -> None:
        for _ in range(ms):
            acc_v, acc_i, scans = [0] * 4, [0] * 4, 0
            for k in range(round(1e-3 / STEP)):
                for n, c in enumerate(self.ch):
                    c.step(self.duty[n] / K["FANCTL_DUTY_MAX"] if self.fitted[n] else 0.0, self.vin)
                if k % SCAN == SCAN - 1:
                    s = FFI.new("fanctl_samples_t *")
                    for n, c in enumerate(self.ch):
                        s.v[n], s.i[n] = adc(c.v_node / 4), adc(c.i_fan * SHUNT)
                        acc_v[n] += s.v[n]
                        acc_i[n] += s.i[n]
                    s.vin = adc(self.vin / 4)
                    scans += 1
                    off = LIB.fanctl_fast(self.f, s)
                    for n in range(4):
                        if off & (1 << n):
                            self.duty[n] = 0
                            self.off_at_us = self.ms * 1000 + (k + 1) * STEP * 1e6
            avg = FFI.new("fanctl_samples_t *")
            for n in range(4):
                avg.v[n], avg.i[n] = acc_v[n] // scans, acc_i[n] // scans
            avg.vin = adc(self.vin / 4)
            avg.fitted = sum(1 << n for n in range(4) if self.fitted[n])
            out = FFI.new("uint16_t[4]")
            LIB.fanctl_tick(self.f, avg, out)
            self.duty = list(out)
            self.ms += 1

    def read8(self, reg: int) -> int:
        return LIB.fanctl_reg_read(self.f, reg)

    def read16(self, reg: int) -> int:
        lo = self.read8(reg)
        return lo | (self.read8(reg + 1) << 8)

    def write8(self, reg: int, value: int) -> None:
        LIB.fanctl_reg_write(self.f, reg, value)

    def write16(self, reg: int, value: int) -> None:
        self.write8(reg, value & 0xFF)
        self.write8(reg + 1, value >> 8)

    def chreg(self, n: int, field: str) -> int:
        return K["FANCTL_REG_CHANNEL0"] + K["FANCTL_REG_CHANNEL_SIZE"] * n + K[f"FANCTL_CH_{field}"]

    def set_mv(self, n: int, mv: int) -> None:
        self.write16(self.chreg(n, "SETPOINT"), mv)

    def flags(self, n: int) -> int:
        return self.read8(self.chreg(n, "FLAGS"))

    def status(self) -> int:
        return self.read8(K["FANCTL_REG_STATUS"])

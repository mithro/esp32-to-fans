#!/usr/bin/env python3
"""Generate the PCB of the fan controller, hardware/esp32-to-fans/esp32-to-fans.kicad_pcb.

Run it inside the pinned KiCad release (it needs KiCad's pcbnew module):

    uv run scripts/in_kicad.py python3 scripts/generate_pcb.py            # place, then apply the committed routing
    uv run scripts/in_kicad.py python3 scripts/generate_pcb.py --dsn      # also write the autorouter's input

The parts, their footprints and the nets come from the schematic, through
KiCad's own netlist, so the board always matches it.  This script decides
only where each part sits (PLACE below), the board outline, the copper zones
and the design rules.  The tracks come from
hardware/esp32-to-fans/routing/esp32-to-fans.ses, the result of running the
Freerouting autorouter on the --dsn output (scripts/route_pcb.py); that file
is committed, so regenerating the board does not depend on the autorouter.

Positions are in mm from the board's top-left corner.
"""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import pcbnew

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import generate_schematic as gen  # noqa: E402

OUT = gen.OUT
NAME = gen.project.name
PCB = OUT / f"{NAME}.kicad_pcb"
PRO = OUT / f"{NAME}.kicad_pro"
ROUTING = OUT / "routing"
SES = ROUTING / f"{NAME}.ses"
DSN = ROUTING / f"{NAME}.dsn"
LIB = OUT / "fans.pretty"
STOCK = pathlib.Path("/usr/share/kicad/footprints")

ORIGIN = (100.0, 60.0)  # where the board's top-left corner sits on the page
W, H = 88.0, 66.0
MM = pcbnew.FromMM

# --------------------------------------------------------------------------
# Placement: reference -> (x, y, rotation in degrees).
# --------------------------------------------------------------------------
PLACE: dict[str, tuple[float, float, float]] = {
    # Mounting holes.
    "H1": (4, 4, 0), "H2": (84, 4, 0), "H3": (4, 62, 0), "H4": (84, 62, 0),
    # Power input, along the top left.
    "J1": (14.5, 14, 0), "F1": (22, 6, 0), "Q1": (22.5, 13.5, 0), "R1": (22.5, 18, 0),
    "D1": (30, 7, 90), "C1": (33, 17.5, 0), "C2": (30, 23.5, 0),
    # 5 V supply.
    "U1": (43, 7, 0), "C3": (35, 7, 90), "C4": (50.5, 5, 0), "D2": (52.5, 9, 0), "C5": (55, 5, 0),
    # CH32V203 and its support parts.
    "U2": (47, 19.5, 0),
    "C10": (40, 15, 0), "C11": (40, 17, 0), "C12": (40, 19, 0), "C13": (40, 21, 0), "C14": (40, 23.3, 0),
    "FB1": (54.5, 14.5, 0), "C15": (54.5, 16.3, 0), "C16": (54.5, 18.1, 0), "R7": (54.5, 19.9, 0), "R8": (54.5, 21.7, 0), "C17": (54.5, 23.5, 0),
    "C18": (43.5, 26, 0), "R9": (47, 26, 0), "R10": (50.5, 26, 0),
    "J4": (58.4, 14, 0),
    # ESP32-C3 SuperMini, USB-C over the top edge, and its pull-ups.
    "U3": (70, 10.63, 0),
    "R2": (83.5, 9.5, 90), "R3": (83.5, 13, 90), "R4": (83.5, 16.5, 90), "R5": (83.5, 20, 90), "R6": (83.5, 23.5, 90),
    # Sensor headers.
    "J2": (62.5, 25.2, 90), "J3": (75, 25.2, 90),
}
# One fan channel, relative to the channel's left edge; y is absolute.
CHANNEL_X0 = [7.0, 25.5, 44.0, 62.5]
CHANNEL: dict[str, tuple[float, float, float]] = {
    "Q{n}01": (2.2, 30, 0), "R{n}01": (6.2, 29, 0), "R{n}02": (6.2, 31.2, 0), "Q{n}02": (10.3, 30, 0), "R{n}03": (13.4, 30, 90),
    "L{n}01": (3.6, 36, 0), "D{n}01": (11, 34.3, 0), "C{n}02": (16.2, 33.5, 90), "C{n}01": (12.2, 40.2, 0),
    "JP{n}01": (2.2, 42, 0), "R{n}04": (5.6, 41.2, 90), "R{n}05": (5.6, 44.6, 90),
    "C{n}03": (9.2, 44.8, 0), "R{n}06": (9.8, 47, 0), "R{n}07": (9.2, 49.3, 0), "C{n}04": (9.2, 51, 0),
    "R{n}08": (14.5, 44.8, 0), "R{n}09": (14.5, 46.5, 0), "Q{n}03": (15, 49.4, 0), "R{n}10": (14.5, 52.2, 0),
    "J{n}01": (4.5, 58.5, 0),
}
for n, x0 in enumerate(CHANNEL_X0, start=1):
    for ref, (dx, y, rot) in CHANNEL.items():
        PLACE[ref.format(n=n)] = (x0 + dx, y, rot)

# Net classes: name -> (track width, clearance, regular expression on KiCad's net name).
CLASSES = {
    "Power": (0.8, 0.25, r"^(\+12V|/VIN_FUSED|Net-\(J1-Pad1\)|/Fan \d/(SW|VFAN|FAN_GND))$"),
    "Supply": (0.4, 0.2, r"^(\+5V|/\+5V_REG|\+3V3|/Voltage controller/\+3V3A)$"),
}
DEFAULT_CLASS = (0.25, 0.2, 0.6, 0.3)  # track, clearance, via diameter, via drill
ANTENNA = (66.5, 18.4, 73.5, 22.2)  # no copper under the SuperMini's ceramic antenna

# Checks KiCad would otherwise report, and why each is switched off.
DRC_IGNORE = {
    "lib_footprint_issues": "the stock footprint libraries are not in a library table here",
    "lib_footprint_mismatch": "as above",
    "silk_overlap": "reference texts of closely packed parts overlap; the fab clips silk off pads",
    "silk_over_copper": "as above",
}
RULES = """(version 1)

# Surface-mount pads join the ground pour directly.  Fine-pitch pads are too
# narrow for thermal spokes; through-hole pads keep theirs for hand soldering.
(rule "smd_pads_solid_in_zones"
	(condition "A.Pad_Type == 'SMD'")
	(constraint zone_connection solid)
)
"""


def at(x: float, y: float) -> pcbnew.VECTOR2I:
    return pcbnew.VECTOR2I(MM(ORIGIN[0] + x), MM(ORIGIN[1] + y))


# --------------------------------------------------------------------------
# The SuperMini footprint (not in KiCad's libraries)
# --------------------------------------------------------------------------
def supermini_footprint() -> str:
    """Two 1x8 rows of 1.0 mm holes, 15.24 mm apart.  Pads 1-8 run down the
    left row from the USB-C end, 9-16 down the right row.  The origin is the
    centre of the pin field.  The module's USB-C end is meant to overhang the
    board edge, so the silkscreen outline leaves that end open."""
    pads = []
    for i in range(8):
        y = (i - 3.5) * 2.54
        shape = "rect" if i == 0 else "circle"
        pads.append(f'\t(pad "{i + 1}" thru_hole {shape} (at -7.62 {y:.2f}) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask"))')
        pads.append(f'\t(pad "{i + 9}" thru_hole circle (at 7.62 {y:.2f}) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask"))')
    # Module outline: 18.00 x 22.52, first pin 1.74 from the USB-C edge.
    top = -3.5 * 2.54 - 1.74
    x0, y0, x1, y1 = -9.0, top, 9.0, top + 22.52

    def line(layer, a, b, c, d, w):
        return f'\t(fp_line (start {a:.2f} {b:.2f}) (end {c:.2f} {d:.2f}) (stroke (width {w}) (type solid)) (layer "{layer}"))'

    def rect(layer, a, b, c, d, w):
        return f'\t(fp_rect (start {a:.2f} {b:.2f}) (end {c:.2f} {d:.2f}) (stroke (width {w}) (type solid)) (fill no) (layer "{layer}"))'

    def text(kind, s, x, y, layer):
        return f'\t(property "{kind}" "{s}" (at {x:.2f} {y:.2f} 0) (layer "{layer}") (effects (font (size 1 1) (thickness 0.15))))'

    s0 = y0 + 2.0  # silkscreen starts inside the board edge
    return "\n".join([
        '(footprint "ESP32-C3-SuperMini"', '\t(version 20241229)', '\t(generator "generate_pcb.py")', '\t(layer "F.Cu")',
        '\t(descr "ESP32-C3 SuperMini module on two 1x8 2.54 mm pin rows 15.24 mm apart; USB-C at the pad 1 / pad 9 end, overhanging the board edge")',
        text("Reference", "REF**", 0, 3.0, "F.SilkS"), text("Value", "ESP32-C3-SuperMini", 0, 0, "F.Fab"),
        '\t(attr through_hole)',
        rect("F.Fab", x0, y0, x1, y1, 0.1), rect("F.Fab", -4.5, y0 - 1.5, 4.5, y0 + 5.85, 0.1),
        rect("F.CrtYd", x0 - 0.25, y0 + 0.75, x1 + 0.25, y1 + 0.25, 0.05),
        line("F.SilkS", x0, s0, x0, y1, 0.12), line("F.SilkS", x1, s0, x1, y1, 0.12), line("F.SilkS", x0, y1, x1, y1, 0.12),
        '\t(fp_text user "USB" (at 0 %.2f 0) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))' % (y0 + 3.5),
        *pads, ")", "",
    ])


def load_footprint(fpid: str) -> pcbnew.FOOTPRINT:
    lib, name = fpid.split(":")
    path = LIB if lib == "fans" else STOCK / f"{lib}.pretty"
    fp = pcbnew.FootprintLoad(str(path), name)
    if fp is None:
        raise SystemExit(f"footprint {fpid} not found")
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    return fp


def kicad_netlist() -> ET.ElementTree:
    """KiCad's netlist of the committed schematic."""
    with tempfile.TemporaryDirectory(prefix="kicad-pcb-", dir=OUT.parent) as tmp:
        net = pathlib.Path(tmp) / "netlist.xml"
        r = subprocess.run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadxml", "--output", str(net), str(OUT / f"{NAME}.kicad_sch")], capture_output=True, text=True)
        if not net.exists():
            raise SystemExit(f"kicad-cli produced no netlist:\n{r.stdout}{r.stderr}")
        return ET.parse(net)


# --------------------------------------------------------------------------
# Building the board
# --------------------------------------------------------------------------
def build() -> pcbnew.BOARD:
    LIB.mkdir(parents=True, exist_ok=True)
    (LIB / "ESP32-C3-SuperMini.kicad_mod").write_text(supermini_footprint())
    (OUT / "fp-lib-table").write_text('(fp_lib_table\n  (version 7)\n  (lib (name "fans")(type "KiCad")(uri "${KIPRJMOD}/fans.pretty")(options "")(descr "Footprints of this project"))\n)\n')
    (OUT / f"{NAME}.kicad_dru").write_text(RULES)
    if PCB.exists():
        PCB.unlink()
    PRO.write_text(json.dumps(gen.project.project_settings(), indent=2, sort_keys=True) + "\n")

    board = pcbnew.NewBoard(str(PCB))
    board.SetCopperLayerCount(2)
    tree = kicad_netlist()

    # Design rules and net classes.
    bds = board.GetDesignSettings()
    bds.m_MinClearance = MM(0.2)
    bds.m_CopperEdgeClearance = MM(0.25)
    bds.m_TrackMinWidth = MM(0.15)  # the autorouter necks down to reach the 0.5 mm pitch pads
    bds.m_MinResolvedSpokes = 1  # every ground pad is also joined by a track
    bds.m_HoleClearance = MM(0.25)
    bds.m_MinThroughDrill = MM(0.3)
    track, clearance, via, drill = DEFAULT_CLASS
    settings = bds.m_NetSettings
    default = settings.GetDefaultNetclass()
    default.SetTrackWidth(MM(track))
    default.SetClearance(MM(clearance))
    default.SetViaDiameter(MM(via))
    default.SetViaDrill(MM(drill))
    for cname, (width, clear, _) in CLASSES.items():
        nc = pcbnew.NETCLASS(cname)
        nc.SetTrackWidth(MM(width))
        nc.SetClearance(MM(clear))
        nc.SetViaDiameter(MM(0.8))
        nc.SetViaDrill(MM(0.4))
        settings.SetNetclass(cname, nc)

    # Nets, with KiCad's names for them.
    nets: dict[str, pcbnew.NETINFO_ITEM] = {}
    pad_net: dict[tuple[str, str], str] = {}
    classed: dict[str, list[str]] = {c: [] for c in CLASSES}
    for e in sorted(tree.iter("net"), key=lambda e: e.get("name")):
        name = e.get("name")
        nodes = [(n.get("ref"), n.get("pin")) for n in e.iter("node") if not n.get("ref").startswith("#")]
        if not nodes:
            continue
        nets[name] = pcbnew.NETINFO_ITEM(board, name)
        board.Add(nets[name])
        for node in nodes:
            pad_net[node] = name
        for cname, (_, _, pattern) in CLASSES.items():
            if re.match(pattern, name):
                settings.SetNetclassPatternAssignment(name, cname)
                classed[cname].append(name)
    for cname, names in classed.items():
        print(f"net class {cname}: {len(names)} nets")

    # Footprints.
    parts = {part.ref.format(n=n): part for sheet, paths in gen.project.sheets() for _, n in paths for part in sheet.parts if not part.power}
    comps = {c.get("ref"): c for c in tree.iter("comp") if not c.get("ref").startswith("#")}
    if set(comps) != set(PLACE):
        raise SystemExit(f"placement and schematic differ: only placed {sorted(set(PLACE) - set(comps))}, only in schematic {sorted(set(comps) - set(PLACE))}")
    for ref in sorted(comps, key=lambda r: (re.sub(r"\d+", "", r), int(re.sub(r"\D", "", r)))):
        comp, part = comps[ref], parts[ref]
        fp = load_footprint(comp.findtext("footprint"))
        fp.SetReference(ref)
        fp.SetValue(comp.findtext("value"))
        x, y, rot = PLACE[ref]
        fp.SetPosition(at(x, y))
        fp.SetOrientationDegrees(rot)
        fp.SetPath(pcbnew.KIID_PATH(comp.find("sheetpath").get("tstamps") + comp.findtext("tstamps")))
        fp.SetField("Description", part.description)
        fp.SetField("Datasheet", "~")
        if part.lcsc:
            fp.SetField("LCSC", part.lcsc)
            fp.GetField("LCSC").SetVisible(False)
        fp.SetExcludedFromBOM(not part.in_bom)
        if ref.startswith("H"):
            fp.Reference().SetVisible(False)
        for pad in fp.Pads():
            net = pad_net.get((ref, pad.GetNumber()))
            if net:
                pad.SetNet(nets[net])
        board.Add(fp)

    # Outline.
    edge = pcbnew.PCB_SHAPE(board)
    edge.SetShape(pcbnew.SHAPE_T_RECT)
    edge.SetStart(at(0, 0))
    edge.SetEnd(at(W, H))
    edge.SetLayer(pcbnew.Edge_Cuts)
    edge.SetWidth(MM(0.1))
    board.Add(edge)

    return board


def add_ground_pour(board: pcbnew.BOARD) -> None:
    """Ground pour on both layers.  It is added after the autorouter has run:
    the router joins every ground pad with tracks, as for any other net, so
    ground does not depend on the pour reaching every pad."""
    gnd = board.FindNet("GND")
    for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
        zone = pcbnew.ZONE(board)
        zone.SetLayer(layer)
        zone.SetNet(gnd)
        zone.SetZoneName(f"GND {board.GetLayerName(layer)}")
        outline = zone.Outline()
        outline.NewOutline()
        for x, y in ((0, 0), (W, 0), (W, H), (0, H)):
            outline.Append(at(x, y))
        zone.SetMinThickness(MM(0.25))
        zone.SetLocalClearance(MM(0.3))
        zone.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
        zone.SetThermalReliefGap(MM(0.3))
        zone.SetThermalReliefSpokeWidth(MM(0.5))
        zone.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        board.Add(zone)


def add_antenna_keepout(board: pcbnew.BOARD) -> None:
    """Keep copper out from under the SuperMini's antenna."""
    keep = pcbnew.ZONE(board)
    keep.SetIsRuleArea(True)
    keep.SetZoneName("SuperMini antenna")
    keep.SetLayerSet(pcbnew.LSET.AllCuMask())
    for setter in ("SetDoNotAllowZoneFills", "SetDoNotAllowTracks", "SetDoNotAllowVias"):
        getattr(keep, setter)(True)
    keep.SetDoNotAllowPads(False)
    keep.SetDoNotAllowFootprints(False)
    outline = keep.Outline()
    outline.NewOutline()
    x0, y0, x1, y1 = ANTENNA
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        outline.Append(at(x, y))
    board.Add(keep)


def finish_project() -> None:
    """pcbnew writes the board's settings into the project file.  Add the
    schematic's settings and the checks this project switches off, and write
    it in a fixed order."""
    pro = json.loads(PRO.read_text())
    for key, value in gen.project.project_settings().items():
        if isinstance(value, dict) and isinstance(pro.get(key), dict):
            pro[key].update(value)
        else:
            pro[key] = value
    severities = pro["board"]["design_settings"].setdefault("rule_severities", {})
    for check in DRC_IGNORE:
        severities[check] = "ignore"
    PRO.write_text(json.dumps(pro, indent=2, sort_keys=True) + "\n")


def main() -> None:
    # pcbnew gives every new item a random UUID and writes items in UUID
    # order.  Seeding its generator makes both the same on every run.
    pcbnew.KIID.SeedGenerator(20261222)
    board = build()
    add_antenna_keepout(board)
    ROUTING.mkdir(parents=True, exist_ok=True)
    if "--dsn" in sys.argv:
        pcbnew.ExportSpecctraDSN(board, str(DSN))
        print(f"wrote {DSN}")
    if SES.exists():
        pcbnew.ImportSpecctraSES(board, str(SES))
    else:
        print(f"no routing yet: {SES} does not exist")
    add_ground_pour(board)
    pcbnew.SaveBoard(str(PCB), board)
    finish_project()
    # Fill the zones on the board as KiCad loads it, with the project's rules.
    board = pcbnew.LoadBoard(str(PCB))
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.SaveBoard(str(PCB), board)
    finish_project()
    print(f"{PCB}: {len(board.GetFootprints())} footprints, {len(board.GetTracks())} track segments and vias")


if __name__ == "__main__":
    main()

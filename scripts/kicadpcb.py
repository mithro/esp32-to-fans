"""Build a KiCad board from a schematic, a list of positions and a routing file.

generate_pcb.py describes each board as a BoardSpec and hands it to
generate().  Everything here is common to the boards: reading the netlist,
design rules, placing parts and their reference labels, keep-outs for the
autorouter, applying its result, widening tracks, ground pours and ground
vias.  Needs KiCad's own Python; see in_kicad.py.
"""

from __future__ import annotations

import json
import math
import pathlib
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Callable

import pcbnew

from kicadsch import Project

STOCK = pathlib.Path("/usr/share/kicad/footprints")
ORIGIN = (100.0, 60.0)  # where a board's top-left corner sits on the page
MM = pcbnew.FromMM
Box = tuple[float, float, float, float]  # left, top, right, bottom, in mm from the board's top-left corner

DEFAULT_CLASS = (0.25, 0.2)  # track, clearance
POWER_VIA = (1.0, 0.5)  # diameter, drill, for the Input and Power classes
MIN_TRACK = 0.13  # just above the 0.127 mm (5 mil) that fabs quote; see widen_tracks() for where tracks stay narrow
VIA = (0.7, 0.3)  # diameter, drill: a 0.2 mm annular ring, for every class
EDGE_KEEPOUT = 0.6  # no tracks or vias this close to the board edge
STITCH_PITCH = 2.5  # ground vias joining the two pours, on this grid wherever there is room

# Checks KiCad would otherwise report, and why each is switched off.
DRC_IGNORE = {
    "lib_footprint_issues": "the stock footprint libraries are not in a library table here",
    "lib_footprint_mismatch": "as above",
}
SILK_TEXT = (0.8, 0.15)  # height and line width of the reference labels
RULES = """(version 1)

# Surface-mount pads join the pours directly; fine-pitch pads are too narrow
# for thermal spokes.  (The zones themselves also join every pad solidly.)
(rule "smd_pads_solid_in_zones"
	(condition "A.Pad_Type == 'SMD'")
	(constraint zone_connection solid)
)
"""


@dataclass
class BoardSpec:
    """What makes one board different from another.  Positions are in mm from
    the board's top-left corner."""

    project: Project  # its schematic
    out: pathlib.Path  # its directory
    width: float
    height: float
    seed: int  # for the UUIDs pcbnew gives new items
    place: dict[str, tuple[float, float, float]]  # reference -> x, y, rotation in degrees, counter-clockwise
    classes: dict[str, tuple[float, float, str, int]]  # name -> track width, clearance, nets (a regular expression), how many
    text: list[tuple[str, float, float, tuple[float, float], float, int]]  # text, centre x and y, height and width, angle, characters to keep room for
    footprints: dict[str, str] = field(default_factory=dict)  # the project's own footprints
    underside: set[str] = field(default_factory=set)  # parts on the bottom of the board
    reserved: list[Box] = field(default_factory=list)  # where no reference label may go
    may_label: Callable[[str, Box], bool] = lambda ref, box: True  # whether this part's label may go there
    draw: Callable[[pcbnew.BOARD], None] = lambda board: None  # more silkscreen
    check: Callable[[pcbnew.BOARD], None] = lambda board: None  # stops if something on the board is wrong
    # The +12 V copper on the top layer, if this script lays it: its outline,
    # and the same area as the rectangles the autorouter is kept out of.
    bus: list[tuple[float, float]] = field(default_factory=list)
    bus_boxes: list[Box] = field(default_factory=list)
    # Short top-layer tracks laid before the autorouter runs, which it must keep: net, width, points.
    wires: list[tuple[str, float, list[tuple[float, float]]]] = field(default_factory=list)
    quiet: dict[str, Box] = field(default_factory=dict)  # name -> area with no tracks on the bottom layer
    antenna: Box | None = None  # no copper on either layer
    thermal: list[tuple[float, float, float, float, float]] = field(default_factory=list)  # areas with ground vias on a finer grid, and its pitch
    no_stitching: list[Box] = field(default_factory=list)  # no ground vias here

    @property
    def pcb(self) -> pathlib.Path:
        return self.out / f"{self.project.name}.kicad_pcb"

    @property
    def pro(self) -> pathlib.Path:
        return self.out / f"{self.project.name}.kicad_pro"

    @property
    def routing(self) -> pathlib.Path:
        return self.out / "routing"

    @property
    def ses(self) -> pathlib.Path:
        return self.routing / f"{self.project.name}.ses"

    @property
    def dsn(self) -> pathlib.Path:
        return self.routing / f"{self.project.name}.dsn"

    @property
    def lib(self) -> pathlib.Path:
        return self.out / "fans.pretty"


def at(x: float, y: float) -> pcbnew.VECTOR2I:
    return pcbnew.VECTOR2I(MM(ORIGIN[0] + x), MM(ORIGIN[1] + y))


def load_footprint(spec: BoardSpec, fpid: str) -> pcbnew.FOOTPRINT:
    lib, name = fpid.split(":")
    path = spec.lib if lib == "fans" else STOCK / f"{lib}.pretty"
    fp = pcbnew.FootprintLoad(str(path), name)
    if fp is None:
        raise SystemExit(f"footprint {fpid} not found")
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    return fp


def kicad_netlist(spec: BoardSpec) -> ET.ElementTree:
    """KiCad's netlist of the committed schematic."""
    with tempfile.TemporaryDirectory(prefix="kicad-pcb-", dir=spec.out.parent) as tmp:
        net = pathlib.Path(tmp) / "netlist.xml"
        r = subprocess.run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadxml", "--output", str(net), str(spec.out / f"{spec.project.name}.kicad_sch")], capture_output=True, text=True)
        if not net.exists():
            raise SystemExit(f"kicad-cli produced no netlist:\n{r.stdout}{r.stderr}")
        return ET.parse(net)


def build(spec: BoardSpec) -> pcbnew.BOARD:
    if spec.footprints:
        spec.lib.mkdir(parents=True, exist_ok=True)
        for name, text in spec.footprints.items():
            (spec.lib / f"{name}.kicad_mod").write_text(text)
        (spec.out / "fp-lib-table").write_text('(fp_lib_table\n  (version 7)\n  (lib (name "fans")(type "KiCad")(uri "${KIPRJMOD}/fans.pretty")(options "")(descr "Footprints of this project"))\n)\n')
    (spec.out / f"{spec.project.name}.kicad_dru").write_text(RULES)
    if spec.pcb.exists():
        spec.pcb.unlink()
    spec.pro.write_text(json.dumps(spec.project.project_settings(), indent=2, sort_keys=True) + "\n")

    board = pcbnew.NewBoard(str(spec.pcb))
    board.SetCopperLayerCount(2)
    tree = kicad_netlist(spec)

    # Design rules and net classes.
    bds = board.GetDesignSettings()
    bds.m_MinClearance = MM(0.2)
    bds.m_CopperEdgeClearance = MM(0.25)
    bds.m_TrackMinWidth = MM(MIN_TRACK)
    bds.m_HoleClearance = MM(0.25)
    bds.m_MinThroughDrill = MM(0.3)
    track, clearance = DEFAULT_CLASS
    settings = bds.m_NetSettings
    default = settings.GetDefaultNetclass()
    default.SetTrackWidth(MM(track))
    default.SetClearance(MM(clearance))
    default.SetViaDiameter(MM(VIA[0]))
    default.SetViaDrill(MM(VIA[1]))
    for cname, (width, clear, _, _) in spec.classes.items():
        nc = pcbnew.NETCLASS(cname)
        nc.SetTrackWidth(MM(width))
        nc.SetClearance(MM(clear))
        via = POWER_VIA if cname in ("Input", "Power") else VIA
        nc.SetViaDiameter(MM(via[0]))
        nc.SetViaDrill(MM(via[1]))
        settings.SetNetclass(cname, nc)
    intended = {pin: name for name, pins in spec.project.netlist().items() for pin in pins}

    # Nets, with KiCad's names for them.
    nets: dict[str, pcbnew.NETINFO_ITEM] = {}
    pad_net: dict[tuple[str, str], str] = {}
    classed: dict[str, list[str]] = {c: [] for c in spec.classes}
    for e in sorted(tree.iter("net"), key=lambda e: e.get("name")):
        name = e.get("name")
        nodes = [(n.get("ref"), n.get("pin")) for n in e.iter("node") if not n.get("ref").startswith("#")]
        if not nodes:
            continue
        nets[name] = pcbnew.NETINFO_ITEM(board, name)
        board.Add(nets[name])
        for node in nodes:
            pad_net[node] = name
        ours = {intended[node] for node in nodes if node in intended}  # empty for a pin left open
        if len(ours) > 1:
            raise SystemExit(f"KiCad's net {name} mixes the intended nets {sorted(ours)}")
        our_name = next(iter(ours), "")
        for cname, (_, _, pattern, _) in spec.classes.items():
            if re.match(pattern, our_name):
                settings.SetNetclassPatternAssignment(name, cname)
                classed[cname].append(name)
                break
    for cname, names in classed.items():
        if len(names) != spec.classes[cname][3]:
            raise SystemExit(f"net class {cname}: expected {spec.classes[cname][3]} nets, found {sorted(names)}")
        print(f"net class {cname}: {len(names)} nets")

    # Footprints.
    parts = {part.ref.format(n=n): part for sheet, paths in spec.project.sheets() for _, n in paths for part in sheet.parts if not part.power}
    comps = {c.get("ref"): c for c in tree.iter("comp") if not c.get("ref").startswith("#")}
    if set(comps) != set(spec.place):
        raise SystemExit(f"placement and schematic differ: only placed {sorted(set(spec.place) - set(comps))}, only in schematic {sorted(set(comps) - set(spec.place))}")
    for ref in sorted(comps, key=lambda r: (re.sub(r"\d+", "", r), int(re.sub(r"\D", "", r)))):
        comp, part = comps[ref], parts[ref]
        fp = load_footprint(spec, comp.findtext("footprint"))
        fp.SetReference(ref)
        fp.SetValue(comp.findtext("value"))
        x, y, rot = spec.place[ref]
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
        if ref in spec.underside:  # pcbnew crashes if it is not on a board yet
            fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
            fp.SetOrientationDegrees(rot + 180)  # flipping left to right leaves it half a turn round

    # Outline.
    edge = pcbnew.PCB_SHAPE(board)
    edge.SetShape(pcbnew.SHAPE_T_RECT)
    edge.SetStart(at(0, 0))
    edge.SetEnd(at(spec.width, spec.height))
    edge.SetLayer(pcbnew.Edge_Cuts)
    edge.SetWidth(MM(0.1))
    board.Add(edge)

    return board


def place_references(spec: BoardSpec, board: pcbnew.BOARD) -> tuple[int, int]:
    """Put each reference label beside its part where there is room: above,
    below, right or left of the part's courtyard, upright or turned, clear of
    every other part, label, hole and the board edge.  A label with nowhere
    to go is hidden on the silkscreen; it stays on the fabrication layer.
    Returns (shown, hidden)."""
    mm = pcbnew.ToMM
    ox, oy = ORIGIN
    height, thickness = SILK_TEXT
    gap = 0.2
    yards = {}
    for fp in board.GetFootprints():
        if fp.GetReference() in spec.underside:  # only its holes and pads are on this side
            holes = [pad.GetBoundingBox() for pad in fp.Pads()]
            yards[fp.GetReference()] = (min(mm(b.GetLeft()) for b in holes) - ox, min(mm(b.GetTop()) for b in holes) - oy, max(mm(b.GetRight()) for b in holes) - ox, max(mm(b.GetBottom()) for b in holes) - oy)
            continue
        box = fp.GetCourtyard(pcbnew.F_CrtYd).BBox()
        yards[fp.GetReference()] = (mm(box.GetLeft()) - ox, mm(box.GetTop()) - oy, mm(box.GetRight()) - ox, mm(box.GetBottom()) - oy)
    taken: list[tuple[float, float, float, float]] = list(spec.reserved)
    for _, x, y, (tall, wide), angle, n in spec.text:
        w, h = (n * wide * 0.45, tall * 0.7) if angle == 0 else (tall * 0.7, n * wide * 0.45)
        taken.append((x - w, y - h, x + w, y + h))
    shown = hidden = 0

    def free(box, own):
        x0, y0, x1, y1 = box
        if x0 < 0.6 or y0 < 0.6 or x1 > spec.width - 0.6 or y1 > spec.height - 0.6:
            return False
        if not spec.may_label(own, box):
            return False
        for ref, (a, b, c, d) in yards.items():
            if ref != own and x0 < c and a < x1 and y0 < d and b < y1:
                return False
        return not any(x0 < c and a < x1 and y0 < d and b < y1 for a, b, c, d in taken)

    # Large parts first: their labels have the fewest places to go.
    order = sorted(board.GetFootprints(), key=lambda fp: (-(yards[fp.GetReference()][2] - yards[fp.GetReference()][0]) * (yards[fp.GetReference()][3] - yards[fp.GetReference()][1]), fp.GetReference()))
    for fp in order:
        ref = fp.GetReference()
        text = fp.Reference()
        if ref.startswith("H") or ref in spec.underside:
            continue
        a, b, c, d = yards[ref]
        w, h = len(ref) * height * 0.95 + 0.2, height + 0.3
        cx, cy = (a + c) / 2, (b + d) / 2
        options = [
            (cx, b - gap - h / 2, 0), (cx, d + gap + h / 2, 0), (c + gap + w / 2, cy, 0), (a - gap - w / 2, cy, 0),
            (c + gap + h / 2, cy, 90), (a - gap - h / 2, cy, 90), (a + w / 2, b - gap - h / 2, 0), (c - w / 2, d + gap + h / 2, 0),
        ]
        # Then the same four sides with the label slid along the side: its
        # end level with either end of the part, and half way out past it.
        for y in (b - gap - h / 2, d + gap + h / 2):
            options += [(x, y, 0) for x in (c - w / 2, a + w / 2, a, c)]
        for x, turned in ((c + gap + w / 2, 0), (a - gap - w / 2, 0), (c + gap + h / 2, 90), (a - gap - h / 2, 90)):
            half = (h if turned == 0 else w) / 2
            options += [(x, y, turned) for y in (b + half, d - half, b, d)]
        for x, y, angle in options:
            bw, bh = (w, h) if angle == 0 else (h, w)
            box = (x - bw / 2, y - bh / 2, x + bw / 2, y + bh / 2)
            if free(box, ref):
                text.SetPosition(at(x, y))
                text.SetTextAngleDegrees(angle)
                text.SetKeepUpright(True)
                text.SetVisible(True)
                taken.append(box)
                shown += 1
                break
        else:
            text.SetVisible(False)
            hidden += 1
        text.SetTextSize(pcbnew.VECTOR2I(MM(height), MM(height)))
        text.SetTextThickness(MM(thickness))
    return shown, hidden


def add_ground_pour(spec: BoardSpec, board: pcbnew.BOARD) -> None:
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
        for x, y in ((0, 0), (spec.width, 0), (spec.width, spec.height), (0, spec.height)):
            outline.Append(at(x, y))
        zone.SetMinThickness(MM(0.25))
        zone.SetLocalClearance(MM(0.3))
        # Pads join the pour solidly: the jack's sleeve and the regulator's
        # tab carry the whole return current.  Ground pins of the headers
        # therefore take more heat to solder by hand.
        zone.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
        zone.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        board.Add(zone)


def rule_area(board: pcbnew.BOARD, name: str, layers, points, vias: bool = True) -> None:
    """An area where tracks (and, unless told otherwise, vias) may not go.
    Pads, footprints and zone fills are still allowed."""
    area = pcbnew.ZONE(board)
    area.SetIsRuleArea(True)
    area.SetZoneName(name)
    if isinstance(layers, int):
        area.SetLayer(layers)
    else:
        area.SetLayerSet(layers)
    area.SetDoNotAllowTracks(True)
    area.SetDoNotAllowVias(vias)
    for setter in ("SetDoNotAllowZoneFills", "SetDoNotAllowPads", "SetDoNotAllowFootprints"):
        getattr(area, setter)(False)
    outline = area.Outline()
    outline.NewOutline()
    for x, y in points:
        outline.Append(at(x, y))
    board.Add(area)


def add_keepouts(spec: BoardSpec, board: pcbnew.BOARD) -> None:
    """The areas the autorouter has to stay out of."""
    add_edge_keepouts(spec, board)
    if spec.antenna:
        add_antenna_keepout(spec, board)
    for i, (a, b, c, d) in enumerate(spec.bus_boxes, start=1):
        rule_area(board, f"+12V copper: no tracks ({i})", pcbnew.F_Cu, ((a, b), (c, b), (c, d), (a, d)))
    for name, (a, b, c, d) in spec.quiet.items():
        rule_area(board, name, pcbnew.B_Cu, ((a, b), (c, b), (c, d), (a, d)), vias=False)


def add_text(spec: BoardSpec, board: pcbnew.BOARD) -> None:
    """The board's own silkscreen text."""
    for s, x, y, (tall, wide), angle, _ in spec.text:
        label = pcbnew.PCB_TEXT(board)
        label.SetText(s)
        label.SetLayer(pcbnew.F_SilkS)
        label.SetPosition(at(x, y))
        label.SetTextAngleDegrees(angle)
        label.SetTextSize(pcbnew.VECTOR2I(MM(wide), MM(tall)))
        label.SetTextThickness(MM(0.25 if tall > 1.5 else 0.15))
        board.Add(label)


def check_keepouts(spec: BoardSpec, board: pcbnew.BOARD) -> None:
    """Stop if a pad of a net the autorouter has to route reaches into one of
    the +12 V keep-outs (it would drop that keep-out), or if a +12 V pad is
    not on the +12 V copper."""
    if not spec.bus:
        return
    mm = pcbnew.ToMM
    ox, oy = ORIGIN
    problems = []
    outline = pcbnew.SHAPE_LINE_CHAIN()
    for x, y in spec.bus:
        outline.Append(at(x, y))
    outline.SetClosed(True)
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if not pad.IsOnLayer(pcbnew.F_Cu):
                continue
            box = pad.GetBoundingBox()
            x0, y0, x1, y1 = mm(box.GetLeft()) - ox, mm(box.GetTop()) - oy, mm(box.GetRight()) - ox, mm(box.GetBottom()) - oy
            name = f"{fp.GetReference()} pad {pad.GetNumber()} [{pad.GetNetname()}]"
            if pad.GetNetname() == "+12V":
                if not outline.PointInside(pad.GetPosition()):
                    problems.append(f"{name} is not on the +12 V copper")
            elif any(min(x1, c) - max(x0, a) > 0 and min(y1, d) - max(y0, b) > 0 for a, b, c, d in spec.bus_boxes):
                problems.append(f"{name} reaches into a +12 V keep-out")
    if problems:
        raise SystemExit("\n".join(problems))


def add_bus(spec: BoardSpec, board: pcbnew.BOARD) -> None:
    """The +12 V copper on the top layer."""
    zone = pcbnew.ZONE(board)
    zone.SetLayer(pcbnew.F_Cu)
    zone.SetNet(board.FindNet("+12V"))
    zone.SetZoneName("+12V bar")
    zone.SetAssignedPriority(1)
    outline = zone.Outline()
    outline.NewOutline()
    for x, y in spec.bus:
        outline.Append(at(x, y))
    zone.SetMinThickness(MM(0.25))
    zone.SetLocalClearance(MM(0.3))
    zone.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    zone.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    board.Add(zone)


def strip_net(dsn: pathlib.Path, net: str | None) -> None:
    """Tidy the autorouter's input.  With ``net``, take that net out of it: its
    pads stay as obstacles, but the router is not asked to connect them."""
    text = dsn.read_text()
    if net:
        block = re.compile(r"\n    \(net " + re.escape(net) + r"\n(?:      .*\n)*?    \)")
        text, n = block.subn("", text)
        if n != 1:
            raise SystemExit(f"{dsn}: expected one (net {net} ...) block, found {n}")
        text, n = re.subn(r"(\(class [^\n]*?) " + re.escape(net) + r"(?=[ \n])", r"\1", text)
        if n != 1:
            raise SystemExit(f"{dsn}: {net} is in {n} classes")
    # KiCad writes the file's absolute path into its first line.
    text, n = re.subn(r'\A\(pcb "[^"\n]*"', f'(pcb "{dsn.name}"', text)
    if n != 1:
        raise SystemExit(f"{dsn}: no (pcb \"...\") header")
    dsn.write_text(text)


def add_antenna_keepout(spec: BoardSpec, board: pcbnew.BOARD) -> None:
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
    x0, y0, x1, y1 = spec.antenna
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        outline.Append(at(x, y))
    board.Add(keep)


def add_edge_keepouts(spec: BoardSpec, board: pcbnew.BOARD) -> None:
    """Keep tracks and vias away from the board edge."""
    k = EDGE_KEEPOUT
    for i, (x0, y0, x1, y1) in enumerate(((0, 0, spec.width, k), (0, spec.height - k, spec.width, spec.height), (0, k, k, spec.height - k), (spec.width - k, k, spec.width, spec.height - k))):
        strip = pcbnew.ZONE(board)
        strip.SetIsRuleArea(True)
        strip.SetZoneName(f"Board edge {i + 1}")
        strip.SetLayerSet(pcbnew.LSET.AllCuMask())
        strip.SetDoNotAllowTracks(True)
        strip.SetDoNotAllowVias(True)
        for setter in ("SetDoNotAllowZoneFills", "SetDoNotAllowPads", "SetDoNotAllowFootprints"):
            getattr(strip, setter)(False)
        outline = strip.Outline()
        outline.NewOutline()
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            outline.Append(at(x, y))
        board.Add(strip)


def prune_stitching(board: pcbnew.BOARD, placed: set[tuple[int, int]]) -> int:
    """Remove the stitching vias that join nothing: on each layer the ground
    pour has to reach beyond the via's own pad.  (Inside the +12 V copper the
    ground zone fills only a dot round the via.)  Returns how many were
    removed."""
    pours = [z for z in board.Zones() if not z.GetIsRuleArea() and z.GetNetname() == "GND"]
    reach = MM(1.0)
    removed = 0
    for t in list(board.GetTracks()):
        pos = t.GetPosition()
        if t.GetClass() == "PCB_VIA" and (pos.x, pos.y) in placed:
            around = [pcbnew.VECTOR2I(pos.x + dx, pos.y + dy) for dx, dy in ((reach, 0), (-reach, 0), (0, reach), (0, -reach))]
            if not all(any(z.HitTestFilledArea(z.GetLayer(), p) for p in around) for z in pours):
                board.Remove(t)
                removed += 1
    return removed


def _seg_seg_dist(a, b, c, d) -> float:
    """Shortest distance between segments a-b and c-d (points as (x, y))."""
    def cross(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])

    def point_seg(p, u, v):
        dx, dy = v[0] - u[0], v[1] - u[1]
        n = dx * dx + dy * dy
        t = 0.0 if n == 0 else max(0.0, min(1.0, ((p[0] - u[0]) * dx + (p[1] - u[1]) * dy) / n))
        return math.hypot(p[0] - u[0] - t * dx, p[1] - u[1] - t * dy)

    if a != b and c != d and cross(a, b, c) * cross(a, b, d) < 0 and cross(c, d, a) * cross(c, d, b) < 0:
        return 0.0
    return min(point_seg(a, c, d), point_seg(b, c, d), point_seg(c, a, b), point_seg(d, a, b))


def widen_tracks(spec: BoardSpec, board: pcbnew.BOARD) -> tuple[int, float]:
    """The autorouter leaves a fine-pitch pad at a narrow width and may keep
    that width for the rest of the track.  Widen every such segment to its
    class width, or failing that to a width in between, wherever the copper
    of other nets leaves room.  Pads are treated as their bounding boxes, so
    this errs towards leaving a segment narrow.  Narrow segments are first
    cut into pieces of about a millimetre, so that one tight spot does not
    hold a long run narrow.  Returns the number of pieces widened and the
    length, in mm, still below class width."""
    mm = pcbnew.ToMM
    widths = {name: w for name, (w, _, _, _) in spec.classes.items()}
    clears = {name: c for name, (_, c, _, _) in spec.classes.items()}
    for t in list(board.GetTracks()):
        if t.GetClass() == "PCB_VIA" or mm(t.GetWidth()) >= widths.get(t.GetNetClassName(), DEFAULT_CLASS[0]) - 1e-6:
            continue
        n = int(mm(t.GetLength()) / 1.0)
        if n < 2:
            continue
        a, b = t.GetStart(), t.GetEnd()
        points = [pcbnew.VECTOR2I(a.x + (b.x - a.x) * i // n, a.y + (b.y - a.y) * i // n) for i in range(n + 1)]
        t.SetEnd(points[1])
        for i in range(1, n):
            piece = pcbnew.PCB_TRACK(board)
            piece.SetStart(points[i])
            piece.SetEnd(points[i + 1])
            piece.SetWidth(t.GetWidth())
            piece.SetLayer(t.GetLayer())
            piece.SetNet(t.GetNet())
            board.Add(piece)
    segs, others = [], []  # (track, a, b) ; (net, layers or None, a, b, half width)
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            c = (mm(t.GetPosition().x), mm(t.GetPosition().y))
            others.append([t.GetNetCode(), None, c, c, mm(t.GetWidth(pcbnew.F_Cu)) / 2, clears.get(t.GetNetClassName(), DEFAULT_CLASS[1])])
        else:
            a, b = (mm(t.GetStart().x), mm(t.GetStart().y)), (mm(t.GetEnd().x), mm(t.GetEnd().y))
            entry = [t.GetNetCode(), {t.GetLayer()}, a, b, mm(t.GetWidth()) / 2, clears.get(t.GetNetClassName(), DEFAULT_CLASS[1])]
            others.append(entry)
            segs.append((t, entry))
    boxes = []  # pads, as rectangles
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            box = pad.GetBoundingBox()
            layers = {layer for layer in (pcbnew.F_Cu, pcbnew.B_Cu) if pad.IsOnLayer(layer)} or {pcbnew.F_Cu, pcbnew.B_Cu}
            if pad.GetDrillSize().x:
                layers = {pcbnew.F_Cu, pcbnew.B_Cu}
            boxes.append((pad.GetNetCode(), layers, mm(box.GetLeft()), mm(box.GetTop()), mm(box.GetRight()), mm(box.GetBottom()),
                          clears.get(pad.GetNetClassName(), DEFAULT_CLASS[1])))

    def fits(entry, half: float) -> bool:
        net, layers, a, b, _, clear = entry
        for o in others:
            if o is entry or o[0] == net or (o[1] is not None and not (o[1] & layers)):
                continue
            if _seg_seg_dist(a, b, o[2], o[3]) < half + o[4] + max(clear, o[5]) + 0.005:
                return False
        for onet, olayers, x0, y0, x1, y1, oclear in boxes:
            if onet == net or not (olayers & layers):
                continue
            corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            inside = x0 <= a[0] <= x1 and y0 <= a[1] <= y1
            if inside or min(_seg_seg_dist(a, b, corners[i], corners[(i + 1) % 4]) for i in range(4)) < half + max(clear, oclear) + 0.005:
                return False
        return True

    widened, short = 0, 0.0
    for t, entry in segs:
        target = widths.get(t.GetNetClassName(), DEFAULT_CLASS[0])
        now = mm(t.GetWidth())
        if now >= target - 1e-6:
            continue
        for w in (target, (target + now) / 2 + 0.025, 0.2):
            if now + 1e-6 < w <= target + 1e-6 and fits(entry, w / 2):
                t.SetWidth(MM(w))
                entry[4] = w / 2
                widened += 1
                break
        if mm(t.GetWidth()) < target - 1e-6:
            short += mm(t.GetLength())
    return widened, short


def add_wires(spec: BoardSpec, board: pcbnew.BOARD) -> None:
    """The tracks this board lays by hand.  They are locked: the autorouter's
    input marks them as fixed, and importing its result keeps them."""
    for name, width, points in spec.wires:
        net = board.FindNet(name)
        if net is None:
            raise SystemExit(f"hand-laid track: there is no net {name}")
        for a, b in zip(points, points[1:]):
            t = pcbnew.PCB_TRACK(board)
            t.SetStart(at(*a))
            t.SetEnd(at(*b))
            t.SetWidth(MM(width))
            t.SetLayer(pcbnew.F_Cu)
            t.SetNet(net)
            t.SetLocked(True)
            board.Add(t)


def add_stitching(spec: BoardSpec, board: pcbnew.BOARD) -> set[tuple[int, int]]:
    """Ground vias on a grid, wherever a via clears every pad, track and via
    already there, so that the two ground pours act as one."""
    gnd = board.FindNet("GND")
    radius, gap = VIA[0] / 2, 0.3
    clears = {name: c for name, (_, c, _, _) in spec.classes.items()}

    def room(item) -> float:
        """The gap to leave to this track or pad: more for a class with a wide clearance."""
        return max(gap, clears.get(item.GetNetClassName(), 0) + 0.05)

    mm = pcbnew.ToMM
    segs, pads, vias = [], [], []
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            p = t.GetPosition()
            vias.append((mm(p.x), mm(p.y), mm(t.GetWidth(pcbnew.F_Cu)) / 2))
        else:
            a, b = t.GetStart(), t.GetEnd()
            segs.append((mm(a.x), mm(a.y), mm(b.x), mm(b.y), mm(t.GetWidth()) / 2 + room(t) - gap))
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            box = pad.GetBoundingBox()
            extra = room(pad) - gap
            pads.append((mm(box.GetLeft()) - extra, mm(box.GetTop()) - extra, mm(box.GetRight()) + extra, mm(box.GetBottom()) + extra))
    ox, oy = ORIGIN
    # Not under the antenna, and not through the +12 V copper.
    keep = [(x0 - 1, y0 - 1, x1 + 1, y1 + 1) for x0, y0, x1, y1 in (*([spec.antenna] if spec.antenna else []), *spec.no_stitching, *spec.bus_boxes)]
    placed: set[tuple[int, int]] = set()
    nx, ny = int((spec.width - 4) / STITCH_PITCH), int((spec.height - 4) / STITCH_PITCH)
    points = [(2 + i * STITCH_PITCH, 2 + j * STITCH_PITCH) for j in range(ny + 1) for i in range(nx + 1)]
    for tx0, ty0, tx1, ty1, pitch in spec.thermal:
        points += [(tx0 + i * pitch, ty0 + j * pitch) for j in range(int((ty1 - ty0) / pitch) + 1) for i in range(int((tx1 - tx0) / pitch) + 1)]
    for x, y in points:
        px, py = ox + x, oy + y
        if any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in keep):
            continue
        if any(x0 - radius - gap <= px <= x1 + radius + gap and y0 - radius - gap <= py <= y1 + radius + gap for x0, y0, x1, y1 in pads):
            continue
        if any((px - vx) ** 2 + (py - vy) ** 2 < (radius + vr + gap) ** 2 for vx, vy, vr in vias):
            continue
        if any(_seg_dist(px, py, *s[:4]) < radius + s[4] + gap for s in segs):
            continue
        via = pcbnew.PCB_VIA(board)
        via.SetPosition(pcbnew.VECTOR2I(MM(px), MM(py)))
        via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        via.SetWidth(pcbnew.F_Cu, MM(VIA[0]))
        via.SetDrill(MM(VIA[1]))
        via.SetNet(gnd)
        board.Add(via)
        vias.append((px, py, radius))
        placed.add((MM(px), MM(py)))
    return placed


def _seg_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5


def finish_project(spec: BoardSpec) -> None:
    """pcbnew writes the board's settings into the project file.  Add the
    schematic's settings and the checks this project switches off, and write
    it in a fixed order."""
    pro = json.loads(spec.pro.read_text())
    for key, value in spec.project.project_settings().items():
        if isinstance(value, dict) and isinstance(pro.get(key), dict):
            pro[key].update(value)
        else:
            pro[key] = value
    severities = pro["board"]["design_settings"].setdefault("rule_severities", {})
    for check in DRC_IGNORE:
        severities[check] = "ignore"
    spec.pro.write_text(json.dumps(pro, indent=2, sort_keys=True) + "\n")


def generate(spec: BoardSpec, dsn: bool) -> None:
    """Build the board and write its files; with ``dsn``, the autorouter's input too."""
    # pcbnew gives every new item a random UUID and writes items in UUID
    # order.  Seeding its generator makes both the same on every run.
    pcbnew.KIID.SeedGenerator(spec.seed)
    stitched: set[tuple[int, int]] = set()
    board = build(spec)
    shown, hidden = place_references(spec, board)
    print(f"reference labels: {shown} on the silkscreen, {hidden} hidden for lack of room")
    add_keepouts(spec, board)
    add_text(spec, board)
    spec.draw(board)
    check_keepouts(spec, board)
    spec.check(board)
    # Give every net its class now.  Without this the classes are only
    # resolved as a side effect of exporting the autorouter's input, and the
    # steps below would see different classes with and without --dsn.
    board.SynchronizeNetsAndNetClasses(True)
    add_wires(spec, board)
    spec.routing.mkdir(parents=True, exist_ok=True)
    if dsn:
        pcbnew.ExportSpecctraDSN(board, str(spec.dsn))
        strip_net(spec.dsn, "+12V" if spec.bus else None)
        print(f"wrote {spec.dsn}")
    if spec.ses.exists():
        pcbnew.ImportSpecctraSES(board, str(spec.ses))
    else:
        print(f"no routing yet: {spec.ses} does not exist")
    if spec.ses.exists():
        # The autorouter necks a track down to reach the 0.5 mm pitch pads;
        # hold those necks at the board's minimum width.
        for t in board.GetTracks():
            if t.GetClass() != "PCB_VIA" and t.GetWidth() < MM(MIN_TRACK):
                t.SetWidth(MM(MIN_TRACK))
        stitched = add_stitching(spec, board)
    if spec.bus:
        add_bus(spec, board)
    add_ground_pour(spec, board)
    pcbnew.SaveBoard(str(spec.pcb), board)
    finish_project(spec)
    # Fill the zones on the board as KiCad loads it, with the project's rules.
    board = pcbnew.LoadBoard(str(spec.pcb))
    if spec.ses.exists():
        widened, short = widen_tracks(spec, board)
        print(f"widened {widened} track segments to their class width; {short:.1f} mm of track is still narrower")
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    while stitched and (removed := prune_stitching(board, stitched)):
        print(f"removed {removed} stitching vias that the pour does not reach")
        pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    if stitched:
        print(f"ground stitching vias: {sum(1 for t in board.GetTracks() if t.GetClass() == 'PCB_VIA' and (t.GetPosition().x, t.GetPosition().y) in stitched)}")
    pcbnew.SaveBoard(str(spec.pcb), board)
    finish_project(spec)
    print(f"{spec.pcb}: {len(board.GetFootprints())} footprints, {len(board.GetTracks())} track segments and vias")

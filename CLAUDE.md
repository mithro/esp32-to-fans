# esp32-to-fans

A four-channel 12 V fan controller. On the base board
(`hardware/esp32-to-fans/`) an ESP32-C3 SuperMini running Tasmota drives each
fan's PWM pin and reads its tach, and a CH32V203 measures each fan's voltage and
current. Up to four plug-in voltage boards (`hardware/voltage-board/`), one buck
converter each and controlled by the CH32V203, set the fans' supply voltages; a
jumper cap in a slot gives its fan 12 V instead. Modelled on
[mithro/esp32-to-gps](https://github.com/mithro/esp32-to-gps) and
[mithro/esp32-to-433mhz](https://github.com/mithro/esp32-to-433mhz); follow
their layout, script style and conventions unless there is a reason not to.
The design and the reasons for it are in
`docs/superpowers/specs/2026-12-22-esp32-to-fans-design.md`.

## Git workflow (mandatory)

- **Small, logical commits.** Each commit is one logical unit of work. Commit
  messages use the "Area: what changed" style.
- **One branch per logical piece of work, in its own worktree**, created from
  `origin/main` (use the `superpowers:using-git-worktrees` skill).
- **The primary worktree stays at exactly `origin/main`.** Never commit, edit
  files, or switch branches in the primary checkout. The only permitted change
  there is a fast-forward. If it is dirty or has diverged, report it.
- Never push, open PRs or merge to `main` without the user asking.

## Project rules

- **Everything under `hardware/` and `docs/images/` is generated** by the
  scripts in `scripts/`. Edit the scripts, never the generated files, and
  commit the regenerated files with the change. CI checks that the block
  diagram, schematic and board regenerate byte-identically; it does not run
  `render_images.py`.
- **KiCad is pinned** (`KICAD_VERSION` in `scripts/kicadsch.py`). Run anything
  that needs KiCad through `uv run scripts/in_kicad.py ...`; the scripts
  refuse to run under another version.
- **Before committing a hardware change**, run
  `uv run scripts/in_kicad.py python3 scripts/verify_schematic.py` and
  `uv run scripts/in_kicad.py python3 scripts/verify_pcb.py`; both must exit 0.
- **After moving a part or changing the netlist**, reroute (see
  `docs/regenerating.md`) and commit the new `routing/*.ses` with the change. The
  autorouter is not deterministic; its result is committed, not rerun.
- **Freerouting's keep-outs:** it ignores a keep-out with a concave outline,
  and silently drops a rectangular one that a pad of a routed net reaches
  into. `check_keepouts()` in `kicadpcb.py` guards the second.
- **Parts** must be stocked for assembly by both JLCPCB and NextPCB, from
  their own stores where possible, with the LCSC number on the symbol.
- **Open source tools only** (Python, KiCad, Freerouting, Tasmota).

## Tooling

- Python via `uv` only (`uv run`). Scripts that run on the host carry PEP 723
  `# /// script` headers; the ones that need KiCad's own Python run through
  `scripts/in_kicad.py` and have none.
- Scratch files go in the project-local `tmp/` (gitignored), never `/tmp`.
- Dates are ISO 8601 (YYYY-MM-DD).

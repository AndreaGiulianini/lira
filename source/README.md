# source — the code that generates everything

Every file in `../production/` is produced from here. You edit the code, run `make`, and the PCB,
plate, case and firmware stay in sync.

## Commands

```sh
make all                      # the whole pipeline (plain `make` does the same)

# single steps, e.g. make pcb
make layout                   # layout preview
make pcb                      # PCB: placement and tracks from the code, ground pours, KiCad's DRC
make schematic                # KiCad schematic + ERC + PDF/SVG
make verify                   # circuit.py == PCB == schematic, pin by pin; room between the parts (writes netlist.json)
make check                    # circuit and layout tests against the datasheets (pcb/check_circuit.py)
make plate                    # plate
make fab                      # files for JLCPCB
make case                     # case + 3D-printed plate (STL/STEP) + fit check of the case and of both plates
make firmware                 # RMK firmware (.uf2)
make renders                  # Blender Cycles renders of the keyboard + KiCad pictures of the PCB
make review                   # images + files + posts for a human design review (../production/review/, local: not in git)
make publish                  # copies the finished files into ../production/ and writes its README
make sanitize                 # pins the build timestamps, so a rebuild does not change every file just for its date
make commit m="..."           # commits everything (the build files keep their fixed timestamps)
make clean                    # deletes build/: the next make all starts from scratch
```

Intermediate files live in `build/`; the finished ones are copied into `../production/`
by `publish.py`.

`make renders` exports the PCB and the plate from KiCad as GLB (with every 3D model), makes Cherry-profile keycaps
with KeyV2 (OpenSCAD) and the switch meshes from the kiswitch MX model (`case/render_parts.py`), then runs Blender
headless twice: `case/render.py` for the product shots (front, back, side, top, bottom, exploded, both sides of the
bare PCB) and `case/render_desk.py` for `desk.png`, the keyboard from above on a desk mat with a coiled cable, a mug,
a plant, a notebook, floppy disks and loose keycaps and switches. Pictures go to `build/img/`, the scenes to
`build/render/keyboard.blend` and `desk.blend`, to open in Blender. `RENDER_SAMPLES` sets the Cycles samples (default 128,
denoised); `RENDER_SCALE` the resolution in percent (default 100, e.g. `make renders RENDER_SCALE=25
RENDER_SAMPLES=16` for a quick draft). A full set takes about 10 minutes on an M4.

## Files

| File | What it does |
|---|---|
| `layout.py` | **Single source of truth** for the key arrangement and the matrix |
| `paths.py` | Where the files go: working files in `build/`, finished files in `../production/` |
| `pcb/circuit.py` | **The circuit as data**: every component with its LCSC code, its pins and the net of each pin. The PCB connections, the schematic and the netlist for the checks all come from here, and so do the RP2040's pins for the matrix and the sound card, the notes printed on the schematic, and the list of copper paths to measure (`LAYOUT_PAIRS`) |
| `pcb/gen_pcb.py` | The board: outline, switches, diodes, stabilizers, mounting holes, fiducials, design rules; calls the placement and the tracks below; writes `interface.json` (pin map, port positions) for the firmware and the case |
| `pcb/electronics.py` | Where every part of the electronics strip goes: USB-C, protection, regulator, hub, RP2040 with flash and crystal, buttons, test pads, sound card, jack |
| `pcb/copper.py` | The drawing tools for the tracks: a track through explicit points with its corners cut at 45°, pairs, vias, jumps to the other layer |
| `pcb/route_keys.py` | Tracks of the key field: columns on the bottom, the four rows on the top |
| `pcb/route_usb.py` | Tracks of the USB side: receptacle, protection, regulator, hub, the high-speed pair and the two full-speed pairs |
| `pcb/route_mcu.py` | Tracks of the RP2040: supplies and decoupling, 1.1 V ring, flash, crystal, SWD pads, fan-out of the matrix |
| `pcb/route_audio.py` | Tracks of the sound card: load switch, codec, microphone, amplifier, jack |
| `pcb/finish_pcb.py` | Ground pours on both layers, stitching vias (fine in the electronics strip, coarse in the key field), teardrops |
| `pcb/gen_schematic.py`, `pcb/kicad_sym.py` | KiCad schematic generated from `circuit.py` (symbols taken from the KiCad libraries) |
| `pcb/verify_netlist.py`, `pcb/layout_metrics.py` | Pin-by-pin check: `circuit.py` == PCB == schematic, and no two parts too close to be soldered; writes `netlist.json`, with the copper paths measured on the finished board |
| `pcb/check_circuit.py` | Circuit and layout tests, each from a datasheet page. It reads `netlist.json` and recognises the parts by themselves: it knows nothing of `circuit.py`. When a part changes, change its test from the datasheet, not from the board |
| `pcb/gen_plate.py` | Plate outline: FR4 from JLCPCB (gerbers) or laser cut (DXF, in mm) |
| `pcb/jlc_export.py` | Bill of materials (BOM) and placement file (CPL) for JLCPCB; the rotations come from fitting JLCPCB's own footprint of every part onto the board's pads |
| `mount.py` | Top mount: the plate's ears and back tabs and where its screws go (used by the plate, the case and the fit check) |
| `case/gen_case.py` | Parametric case (build123d), split into printable pieces; top mount: the plate is screwed to the top frame, the PCB hangs from the switches |
| `case/gen_plate_print.py` | 3D-printable plate in two pieces (1.5 mm where the switches clip in, 4 mm ribs, none around the stabilizers), same outline, ears and holes as the FR4 plate (`mount.py`) |
| `case/check_fit.py` | Fit check: PCB, components, plate (FR4 and printed), stabilizers, keys, screws and ports against the printed pieces, assembly paths, thicknesses, print overhangs (report in `build/case/check-fit.txt`). A new part under the PCB needs its height in `HEIGHT_BELOW`, or the check fails |
| `pcb/review_package.py` | Images for a human review (schematic on white, one copper layer per image, close-ups, straight-down 3D), copied with `reviews/review-request.md` (where and what to post) to `../production/review/` |
| `pcb/export_parts.py` | Exports the component positions and outlines from KiCad, plus the plate cut-outs, for the fit check |
| `case/render_parts.py` | Everything the renders need: PCB and plate as GLB from KiCad (placed by `kicad_origin` in `parts.json`), finer case meshes, Cherry-profile keycaps (KeyV2, per row and size), the MX switch split by material, the desk mat print, `scene.json` |
| `case/jack_model.py` | 3D model of the headset jack (KiCad has none for the PJ-320D-4A), into `lib/lira.3dshapes/` |
| `case/render.py` | Blender scene + Cycles renders of the assembled keyboard (case, plate, PCB, switches, keycaps with legends) and an exploded view |
| `case/render_desk.py` | The desk scene (top-down photo of the keyboard on a desk, with props modelled in the script) |
| `case/deskmat.py` | The desk mat's print: a technical drawing of the keyboard (dimensions, Cherry rows, MX cut-out, key matrix) |
| `case/fetch_assets.py` | Downloads the desk's oak texture and the potted plant from Poly Haven (CC0) into `assets/`, once |
| `firmware/gen_firmware.py` | RMK's `keyboard.toml` and `vial.json` (pins from the PCB, layout from `layout.py`, default keymap) |
| `firmware/patch_rmk.py` | RMK 0.9.0 with the three changes this board needs, explained in the file: the matrix waits for its long rows to settle, both after each column and after waking on a key, and the keyboard asks the computer for 100 mA |
| `firmware/rmk/` | RMK project for the RP2040 (no bootloader to add: the RP2040's boot ROM takes the `.uf2` over USB) |
| `publish.py` | Copies the finished files into `../production/` and writes its README |
| `sanitize.py` | Pins the build timestamps in `build/` and `../production/` to a fixed instant, so a rebuild does not change every file just for its date (run by `make publish`). Some files still get different bytes at every build, with the same design in them: the board, the schematic and the gerbers, because KiCad gives every object a random ID, and the firmware, because RMK puts a hash of the build time in it |
| `lib/` | Footprints and 3D models: [kiswitch](https://github.com/kiswitch/kiswitch) (CC-BY-SA 4.0; the hotswap socket and stabilizer models in `lib/3dmodels/`, found through `KICAD6_3RD_PARTY`) and components from LCSC |
| `tools/` | [KeyV2](https://github.com/rsheldiii/KeyV2) (GPL-3.0, parametric keycaps, pinned commit 19f0d2f) |
| `assets/` | Poly Haven CC0 assets of the desk scene (downloaded by `case/fetch_assets.py`) |

## Tools

- KiCad 10 in `~/Applications/KiCad` (its Python runs the `pcb/` scripts)
- `.venv` (Python 3.12 with build123d) for the case
- Rust (target `thumbv6m-none-eabi`), rmkit, cargo-make, flip-link for the firmware
- Google Chrome for the layout preview (`render.sh`)
- Blender 5.1 or later in `/Applications/Blender.app` for the renders (`case/render.py`, run headless by
  `make renders`)
- OpenSCAD with the Manifold backend (Homebrew `openscad@snapshot`) for the KeyV2 keycaps
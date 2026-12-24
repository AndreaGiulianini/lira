# Lira

> [!WARNING]
> **This keyboard has never been built.** It is a design only: no prototype has ever been ordered, assembled or
> powered on, and nothing here has been tested on real hardware. The circuit, PCB, case and firmware are generated and
> checked automatically and reviewed on paper, but passing those checks does not make a working board: there may be
> mistakes that only a real prototype would reveal. **Do not put it into production, sell it or order it in quantity.**
> If you build one anyway, treat it as an untested design: order the minimum quantity and expect to debug it yourself.

A wired 40% keyboard in the [KBDfans Agar Mini](https://kbdfans.com/products/agar-mini) layout, with a numpad on the
left and a split 3u + 3u spacebar.
USB-C, hot-swap MX switches, RMK firmware with Vial, and a built-in USB sound card (3.5 mm headset jack
at the back: headphones and microphone, with a headphone amplifier). 3D-printed case inspired by the Apple
M0110 (1984), top mount: the plate is screwed to the top frame and the PCB hangs from the switches, so no printed
part has to hold the PCB flat.

![keyboard](production/images/desk.jpg)

## The board in brief

| | |
|---|---|
| Keys | 57 hot-swap MX switches, 4 rows × 17 columns, one diode each |
| Microcontroller | Raspberry Pi **RP2040** with a 16 MB QSPI flash. It is programmed over USB from its boot ROM: no probe, no bootloader to flash |
| USB | one USB-C cable into a **CH334P** hub: the computer sees a keyboard and a USB headset, with no drivers to install |
| Sound card | C-Media **HS-100B** headset codec (DAC THD+N −72 dB, SNR 93 dB) and **PAM8908** headphone amplifier (THD+N 0.03 %; 31 mW into 32 Ω with this codec), 3.5 mm CTIA jack. Off until the computer has set the keyboard up, silent before the cable is fully out |
| Power | the cable alone |
| PCB | 334.6 × 100.2 mm, **2 layers**, all the parts on the bottom side. Every track is designed, none is autorouted: the signals run on the bottom, over a ground plane on top that only the four matrix rows and five short links cut |
| Cost | about $12 of parts per board at JLCPCB's unit prices (December 2026), before the boards, the assembly and its fee per extended part |

There used to be a wireless version too (nRF52840 module, LiPo battery). It was dropped in December 2026: the sound card
only works over the cable, so the radio, the cell, the charger and the power switch were things to pay for and never
use. It is still in the git history ([commit `71cdf6e`](../../tree/71cdf6e)).

## Inspiration and credits

None of the ideas here are mine: this board is a combination of things other people made, plus the one thing I
always wanted and could not buy — a headset jack on a keyboard.

- **Layout** — the 40% block with the split 3u + 3u spacebar is KBDfans' [Agar Mini](https://kbdfans.com/products/agar-mini).
  The numpad on the left is my addition, and what makes it 57 keys.
- **Board** — the "40% + numpad in one flat rectangular case" idea and the overall proportions are inspired by the
  [**Lyra**](https://github.com/PiKeeb/lyra-keyboard), designed by **alexbarb** (case) with the PCB by **KGOH** and
  **ILWrites**. Lira is not a copy: it uses the Agar Mini body, a top-mount case and a completely different PCB.
- **The 3.5 mm headset jack** — laptop headphones + microphone built into the keyboard itself. The sound card follows the
  datasheets of its chips; where the codec's gives no capacitor values, they come from C-Media's reference design for the
  CM108B, the same family, compared with the open [HS100B evaluation board](https://github.com/k0swe/hs100b-eval) by Chris Keller (CC BY 4.0).
- **Microcontroller** — Raspberry Pi's own minimum circuit for the RP2040 ("Hardware design with RP2040", the
  Pico's): crystal, flash, decoupling, BOOT and RESET.
- **Case** — the shape and colour follow the Apple M0110 (1984).

Thanks to all of them.

## Where to find things

| Folder | What it contains |
|---|---|
| **[`production/`](production/README.md)** | Everything to build the 57-key keyboard: files for JLCPCB, plate, case to print, firmware, pictures |
| [`guide/`](guide/build-guide.md) | Complete guide: ordering from JLCPCB, what to buy, first programming, printing and assembly |
| [`source/`](source/README.md) | The code that generates everything: edit only here, then regenerate |

`production/` is **self-contained**: it holds everything needed to build the keyboard (the KiCad files use the footprint libraries in `source/lib/`)
and has its own README listing the files and what to do with them:

```
production/
├── README.md                what's inside and what to do with it
├── 1-pcb-jlcpcb/            gerber-pcb.zip, bom.csv, cpl.csv
├── 2-plate/                 the plate: JLCPCB (FR4 gerbers), laser cut (DXF) or 3D printed (2 STL)
├── 3-case-3d-print/         the 4 STL pieces (+ step/)
├── 4-firmware/              .uf2 firmware, vial.json, keyboard.toml
├── 5-schematic-and-checks/  schematic (PDF) and the results of the automatic checks
├── kicad/                   PCB, plate and schematic to open in KiCad
└── images/                  layout, Blender renders: on a desk, every side, exploded, PCB
```

> `production/` is **rewritten** on every regeneration: do not edit it by hand.

## How reliable it is

Everything below is checked on paper and in software, **not a tested board** (see the warning at the top).

The RP2040 circuit is Raspberry Pi's minimal design (the Pico's), with the crystal Raspberry Pi qualified for it; the
hub, the regulator, the codec and the amplifier follow their datasheets. Where each part of the circuit comes from, and
why, is in `5-schematic-and-checks/design-notes.txt`. The circuit, PCB, case and firmware are checked automatically on
every build:

- KiCad's ERC and DRC at every severity, with no errors and no warnings (`erc-kicad.txt`, `drc-kicad.txt`);
- a pin-by-pin comparison of circuit, PCB and schematic, and the room between the parts for soldering
  (`consistency-check.txt`);
- 50 datasheet tests, each naming the page it is based on, which also measure the copper of the finished board: how far
  every decoupling capacitor is from its pin, the length and the skew of the USB pairs (`datasheet-checks.txt`);
- a mechanical fit check of the case and of both plates against the finished PCB, its switches and its stabilizers
  (`fit-check.txt`).

These checks reduce the risk; they do not replace a prototype. The guide, §8, lists what to verify on the first
board.

## Small hardware

| Item | Quantity |
|---|---|
| M2 heat-set inserts (for a 3.2 mm hole, length 3 mm) | 6 (top frame: the plate's ears) |
| M2 × 5 mm socket-head screws (DIN 912) | 6 (plate to top frame) |
| Short M3 heat-set inserts (Ø ~4.5 mm, length 3 mm, for a 4.0 mm hole) | 11 (top frame) |
| M3 × 12 mm socket-head screws (DIN 912) | 8 (front and sides) |
| M3 × 20 mm socket-head screws (DIN 912) | 3 (back: through the PCB's holes and the plate's tabs) |
| Ø 3 × 14 mm alignment pins (steel rod or 3 mm filament) | 4 |
| Ø 12 mm rubber feet | 4 |
| Long 2.5 mm hex key (some M3 screw holes are 21 mm deep) and a 1.5 mm hex key (M2) | 1 + 1 |

## Printing the case

- No supports. **Top frames**: lying on their flat underside (the side the plate screws to), deck up: the STL files are exported tilted, as assembled, so use the slicer's “lay on face” on that flat underside. **Bottom halves**: placed the way they sit
  on the desk.
- PLA or PETG, 3 perimeters, 5 solid top layers and 4 bottom layers. Infill: **top frames** gyroid 15 %,
  **bottom halves** gyroid 8 % or lightning. The strength comes from the walls and the solid layers, not from
  the inside.
- Material (estimate, PLA): about 300–320 g this way, versus about 370 g with 15 % everywhere. The bottom halves
  are already 85 % empty inside: designing cavities into them would cost **more** (tried it: 290 g instead of
  273 g), because every cavity adds walls, a ceiling and ribs that print solid.
- For the fine texture of the M0110: light "fuzzy skin" (0.1 mm) on the outer surfaces, or textured spray
  paint.
- Reference colour: warm beige between `#C8C2A0` and `#D5D0B4` (Pantone 453 was the original).
- The case is split to fit a 256 mm bed: with a bigger printer, change `BED` in
  `source/case/gen_case.py` and regenerate.

## Editing and regenerating

Edit only `source/` (for example `layout.py` for the keys, `case/gen_case.py` for the case), then:

```sh
cd source
make all            # regenerates everything (about 15 minutes on an M4, most of it the Blender renders)
make pcb            # or a single step: see source/README.md
```

Technical details in [`source/README.md`](source/README.md).

## License

[MIT](LICENSE) — that covers everything in this repository that I made.

The firmware is built on [RMK](https://github.com/HaoboGu/rmk) and the embassy crates (MIT / Apache-2.0) and is configured with [Vial](https://get.vial.today) (GPL-2.0, used, not bundled).

Bundled third-party parts keep their own terms and are **not** relicensed by the above: `source/tools/KeyV2`
(GPL-3.0, a git submodule), Raspberry Pi's second-stage boot code in the firmware (BSD-3-Clause), the kiswitch footprints and 3D models under `source/lib/` (CC BY-SA 4.0), and the
vendor symbols/models (KiCad, LCSC). The [Lyra](https://github.com/PiKeeb/lyra-keyboard) and the KBDfans Agar Mini
are cited as inspiration only — no files from either are included here.
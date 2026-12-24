# Lira — build guide: ordering, parts, programming, assembly

> [!WARNING]
> **This keyboard has never been built.** It is a design only: no prototype has ever been ordered, assembled or
> powered on, and nothing here has been tested on real hardware. The circuit, PCB, case and firmware are generated and
> checked automatically and reviewed on paper, but passing those checks does not make a working board: there may be
> mistakes that only a real prototype would reveal. **Do not put it into production, sell it or order it in quantity.**
> If you build one anyway, treat it as an untested design: order the minimum quantity and expect to debug it yourself.

The files are in `production/`.

## The circuit in brief

One USB-C cable goes to a USB hub on the board. Behind the hub there are a **Raspberry Pi RP2040**, which is the
keyboard, and a **USB sound card** with a headset jack. The RP2040's circuit is Raspberry Pi's own minimal design
("Hardware design with RP2040", the circuit of the Pico); the rest follows the datasheets of its chips. The reasons
behind the choices are printed on the schematic and listed in `5-schematic-and-checks/design-notes.txt`.

| Block | Choice | Notes |
|---|---|---|
| Microcontroller | Raspberry Pi **RP2040** (LCSC C2040) with a **W25Q128JV** 16 MB QSPI flash | Programmed over USB from its boot ROM: no bootloader to flash and no SWD probe (§4) |
| Clock | 12 MHz **Abracon ABM8-272-T3** with 2 × 15 pF and 1 kΩ on XOUT | The crystal and the values Raspberry Pi qualified for the RP2040 |
| Power | **AP2112K** 3.3 V regulator from the USB 5 V (it also supplies the USB hub); the RP2040's own regulator makes its 1.1 V core | 0402 capacitors at the RP2040's supply pins, 1–4 mm from them on the same side: 100 nF at the I/O, ADC and core pins, 1 µF at the internal regulator's input and output. USB_VDD shares pin 49's, as in Raspberry Pi's own design; pins 10, 33 and 50, in the middle of the matrix lines, share a neighbour's 5–7 mm away (the one warning in the datasheet checks, Q04) |
| USB-C | HRO TYPE-C-31-M-12, USBLC6-2SC6 ESD protection, SMF5.0A surge clamp, 6.9 µF + 1 Ω on VBUS | Standard JLCPCB parts; 5.1 kΩ on CC1 / CC2 (a plain USB device); the 1 Ω damps the ringing of the cable when it is plugged in |
| USB hub | WCH **CH334P** (USB 2.0), 12 MHz crystal, right behind the USB-C port | The RP2040 is on hub port 3 (through 27 Ω), the sound card on port 4: over the cable the computer sees a hub with a keyboard and a headset |
| Sound card | C-Media **HS-100B** (USB headset codec, no drivers on macOS / Windows / Linux) + Diodes **PAM8908** headphone amplifier, 3.5 mm **headset jack** at the back | Headphones and microphone (4-pole CTIA plugs, as on phones and Macs; plain 3-pole headphones work too). Switched by the RP2040: on once the computer has set the keyboard up (a TPS22919 switch starts it slowly, so the hub does not see a dip), the amplifier 0.2 s later; the amplifier goes off while the computer sleeps and as soon as the USB 5 V starts to fall when the cable is pulled, so there is no click |
| Matrix | 4 rows × 17 columns, 1N4148W diodes (column → row) | The firmware takes the pins from the PCB automatically |
| Indicator | Red LED = Caps Lock | Visible through the rear window |
| Buttons | **BOOT** (restarts into the USB boot ROM when held while the keyboard starts) and **RESET** | BOOT is reachable with a paperclip through the hole under the case; RESET only with the case open |
| Test pads | SWDIO, SWCLK, GND, 3V3, VBUS | On the bottom, labelled on the silkscreen: the SWD pads in one row in front of the RP2040 (D, C, G), for debugging only; 3V3 between the regulator and the hub; VBUS beside the USB-C port |

All SMD components are **on the bottom side** (single-sided JLCPCB assembly). The top side has only the
switches.

**The sound.** The parts were chosen for good sound at a sensible price, not for a hi-fi. The HS-100B is C-Media's chip
for USB headsets: it plays with −72 dB of distortion and noise and a signal-to-noise ratio of 93 dB, it needs no crystal,
and it costs less than the better known CM108B ($2.34 against $3.20 at JLCPCB in December 2026). The amplifier adds
about 0.03 % and drives 32 Ω headphones to 31 mW per channel, which is loud. Its output sits at 0 V, so there are no large
coupling capacitors to thin out the bass. One choice is there because this is a keyboard: the common X5R / X7R ceramic
capacitors are slightly piezoelectric and would turn the knock of every key into a noise in the microphone, so the ones on
the microphone's path and on the codec's reference voltages are tantalum and C0G.

## 1. Ordering the PCB (JLCPCB)

1. Upload `production/1-pcb-jlcpcb/gerber-pcb.zip`. Options: 2 layers, FR4, **1.6 mm**, any colour
   (it stays hidden), **ENIG** finish (flat pads for the fine-pitch chips: 0.4 mm pins on the RP2040, 0.5 mm on the hub, sound chip and amplifier; lead-free HASL also works). The USB-C port and the headset jack stick out past the back edge: Economic assembly needs no edge rails; if JLCPCB asks for them all the same, accept them on the **left and right** edges.
2. Turn on **PCB Assembly** → *Assemble bottom side*: 5 PCBs (JLCPCB's minimum), 2 of them assembled (the minimum). Tick *Confirm parts placement* so that you can check the rotations below before production.
3. Upload `bom.csv` and `cpl.csv` from the same folder.
4. **Check the placement preview**, part by part. The rotations in `cpl.csv` come from fitting JLCPCB's own footprint of
   every part that has an orientation onto the pads of this board, so they should already be right; but JLCPCB can change
   a footprint, and a part soldered the wrong way round is the most expensive mistake here:
   - RP2040, hub (CH334P), sound chip (HS-100B) and amplifier (PAM8908): pin-1 dot in the right corner (compare with
     `kicad/lira.kicad_pcb`); a square chip turned by 90° still sits on its pads, so only the dot tells;
   - W25Q128 flash, AP2112K regulator, USBLC6, TPS22919 switch: pin 1 in the right corner;
   - USB-C: opening towards the edge;
   - 1N4148W diodes: cathode stripe towards pad 1;
   - LED: cathode (pad 1) as in the footprint;
     JLCPCB's own LED drawing calls the anode pin 1, so its pin-1 dot will sit on the other pad: judge the LEDs by
     their cathode mark, not by the dot;
   - the two 12 MHz crystals (4 pads; one next to the hub, one in front of the RP2040): pin-1 mark as in the
     footprint; turned by 90° their contacts land on the ground pads and the chip does not start;
   - the three tantalum capacitors (C121, C122, C127): the bar on the body is the **positive** end and goes on pad 1, the
     side where the silkscreen outline is closed. Reversed, a tantalum capacitor can burn;
   - the SMF5.0A surge clamp next to the USB-C: its cathode band towards the back edge (the VBUS track);
   - headset jack: opening at the rear edge (it sticks out of the board by 1.8 mm; the USB-C by 0.4 mm);
   - hot-swap sockets: their two pads on top of the PCB pads.
5. Choose **Economic** assembly: every part of this board allows it. The parts cost about $12 per board at the unit
   prices of December 2026 (the switch sockets, the flash, the sound chip and the RP2040 make up two thirds of it). 15 of
   the 45 part types are "Extended" and carry a loading fee each: RP2040, its crystal, its 27 Ω USB resistors, the
   sockets, USB-C, USBLC6, SMF5.0A, regulator, hub, sound chip, the sound card's switch, amplifier, jack, the jack's ESD
   diodes and the two C0G capacitors. Everything was in stock on 24 December 2026; the scarcest was the jack (PJ-320D-4A, LCSC C95562)
   with about 1,000 pieces, then the HS-100B (C371351) with about 3,000: check these two before anything else.
6. If JLCPCB's design check mentions **component spacing**: seven capacitors (C1, C5, C6, C11 and C12 next to the RP2040,
   C110 and C112 next to the hub) sit 0.5–0.9 mm from their chip, where JLCPCB recommends 1 mm to leave room for rework.
   That is on purpose: a decoupling capacitor works best close to its pin. All the other parts keep
   the distances of its table.

## 2. The plate: cut by JLCPCB, laser cut or 3D printed

The switches clip into the plate, and the plate is what holds the keyboard together: its 6 ears and 3 back tabs
are screwed to the top frame, and the PCB hangs from the switches. The three versions have the same outline,
holes and openings, so they are interchangeable (same screws, same case).

- **Cut by JLCPCB, FR4 1.6 mm** (recommended: flat and stiff): upload `production/2-plate/jlcpcb/gerber-plate.zip`
  as a normal 2-layer 1.6 mm PCB, with no assembly. The file has no copper, only the outline and the solder mask;
  JLCPCB mills it like any board. Colour: black (looks good under warm grey keycaps) or white. Add a remark to the order (“plate: no copper, outline and holes only”), and choose *Remove Mark*, or JLCPCB prints its order number on the visible plate.
- **Laser cut in metal**: `production/2-plate/laser-cut/plate.dxf` (outline, openings and holes, in mm) for
  1.5 mm aluminium (5052) or steel, e.g. JLCCNC's sheet-metal service or any local laser cutter. Aluminium is a
  little heavier and stiffer than FR4; the switches clip in the same way (MX plates are 1.5 ± 0.1 mm).
- **3D printed**: `production/2-plate/3d-print/plate-left.stl` and `plate-right.stl` (two pieces, because the
  plate is 348 mm long). Print them with the **top face on the bed** (as exported), no supports, PLA or PETG,
  0.2 mm layers, 3 perimeters, 100 % infill (they are thin: about 35 g and 21 g). Where the switches clip in the
  plate is 1.5 mm thick; between the keys a grid of ribs makes it 4 mm thick, which makes it about as stiff as the
  FR4 one (no ribs around the stabilizers: their feet and wires need the room). The two pieces meet along the key boundaries in the middle of the main block, with 0.2 mm between them so that
  the steps do not jam: each has its own ears, and once the switches are in, the switches and the PCB hold them
  together. Check that a switch clips in firmly before printing the whole plate: if it is loose, the printer
  over-extrudes or prints holes too large (the openings are 14.0 mm).

## 3. Parts to buy separately

| What | Notes |
|---|---|
| 57 MX switches (3- or 5-pin) | Hot-swap: they plug in without soldering |
| Keycaps | Agar mini set + **numpad kit**: you need a 2u vertical Enter, a 2u 0, a 1u + and a 1u − (most numpad kits only have a 2u +) |
| **Screw-in PCB** stabilizers | 2 × 2u (numpad 0 and Enter) + 2 for the **3u** spacebars: check that the kit has wires for 3u (38.1 mm spacing) |
| Screws and small hardware | See the README |
| A paperclip | For the BOOT button under the case (only if a firmware update ever goes wrong) |

## 4. First power-up and programming

Do these steps **before** you fit the switches and the case. Nothing else is needed than a USB-C cable: the RP2040
has its USB bootloader in ROM, so there is no programmer to buy and no bootloader to flash.

1. **Power check**: plug in the USB-C. On the test pads you should measure about 5 V on **VBUS** and 3.3 V on
   **3V3**, relative to GND (and 1.1 V across C12, the RP2040's core supply). The computer should find a
   **USB hub** and, because the flash is still empty, a drive called **RPI-RP2**: the RP2040's boot ROM, waiting for a
   firmware. The sound card stays off until the firmware runs (its switch has a pull-down).
2. **Firmware**: drag `lira.uf2` from `production/4-firmware/` onto **RPI-RP2**. The drive disappears and the
   keyboard starts; a moment later the **USB audio device** appears (made by C-Media, USB ID 0d8c:0014). On macOS 14 and later the Finder may stop the copy with error −36: copy it from the Terminal
   instead, `cp -X production/4-firmware/lira.uf2 /Volumes/RPI-RP2/`.
3. **Vial**: open <https://vial.rocks> in Chrome (or the Vial app) with the keyboard connected. To unlock the
   protected features, hold **Esc + Return**.
4. **Future updates**: **fn + Esc** (or "Reboot to bootloader" in Vial) restarts into the boot ROM: the RPI-RP2 drive
   appears, drag the new `.uf2` onto it. If a firmware ever does not start, **hold the BOOT button** (a paperclip
   through the small hole under the case) **while you plug in the cable**: the RP2040 then always starts in the boot
   ROM, whatever is in the flash. With the case open, holding BOOT and pressing RESET does the same. A new firmware
   starts again from its default keymap: save your layout first (Vial, *File → Save current layout*) and load it
   back afterwards.
5. The SWD pads (D, C and G, in a row in front of the RP2040, on the underside) are only for debugging the firmware with
   a probe; you do not need them to build or update the keyboard.

### Default keymap (everything can be changed in Vial)

- **Base**: as printed on the Agar keycaps. Left spacebar = space. Right spacebar = space, but when held it
  turns on the *numbers* layer.
- **Right-hand keys**: right shift, fn, right ⌘ and right option send **↑ → ← ↓** when tapped, and
  act as modifiers when held.
- **Numbers layer** (hold the right spacebar):
  - top row: ` 1 2 3 4 5 6 7 8 9 0 - =
  - H/J = [ ], ; = ', . = /
  - arrows = PgUp / Home / PgDn / End, Tab = Caps Lock
  - numpad = F1–F12, − and + become / and *
- **System layer** (hold fn):
  - Z…N media keys (mute, volume −, volume +, play/pause, previous, next)
  - Backspace = forward delete
  - Esc = bootloader

### Testing and troubleshooting

- **Before the first plug-in**, look at the RP2040 (QFN, 0.4 mm pins) and the hub with a loupe for solder bridges, and plug in through a USB power meter: the whole board should draw roughly 60–150 mA. Much more means a short: unplug at once.
- **Matrix test before closing the case**: after step 4 of §5 (plate, PCB and switches are one unit, still out of the case), plug in, open Vial, hold **Esc + Return** to unlock it and use *Matrix tester*: press every key once. A key that does nothing is usually a switch pin bent under the socket.
- **No RPI-RP2 drive**: measure 3V3 (test pad) and 1.1 V (C12). If both are there, the crystal or the flash is the usual suspect (rotation in JLCPCB's placement, a bridge on the flash pins). Holding BOOT while plugging in must always bring the drive back, whatever is in the flash.
- **No hub / no audio device**: measure VBUS (about 5 V), 3V3 (the hub runs from it) and the hub's 12 MHz crystal area for bridges; the sound card needs the hub, so without a hub there is neither keyboard nor headset. The audio device only appears with the firmware running and the keyboard set up by the computer: then the sound card's 5 V (C113, about 5 V) and GPIO0 (U8's ON pin, 3.3 V) are on.
- **Headphones silent**: check that the computer's output is the C-Media audio device and that the plug is pushed fully home (the jack sits slightly inside the back wall).

## 5. Case: printing and assembly

1. **Print** the 4 pieces in the `3-case-3d-print/` folder, without supports:
   - top frame halves lying on their flat underside (the side the plate screws to), deck up: the STL files are exported tilted, as assembled, so use the slicer's “lay on face” on that flat underside;
   - bottom halves the way they sit on the desk.

   It is a good idea to print a test corner first, to check your printer's tolerances (cut a back corner of a bottom half in the slicer: it has a screw hole, an insert hole and a dowel pin hole).
   - Settings: 3 perimeters, 5 solid layers on top and 4 on the bottom; 15 % gyroid infill for the top frame,
     8 % (or "lightning") for the bottom halves. About 300–320 g of PLA in total (see the README for why it is
     not worth hollowing out the case by designing cavities).
   - Surfaces tilted by only a few degrees (the chamfers on the top frame and the resting surfaces inside the
     bottom halves) come out stepped: use the slicer's variable layer height, or 0.12 mm layers.
   - The case is 377 mm long: if your filament shrinks more than usual (some PETG and ABS), scale the pieces
     in the slicer before printing.
2. **Heat-set inserts**, all in the flat underside of the top frame (with the frame lying face down on the
   table the holes are vertical):
   - M2 (6) for the plate's ears, at the front and at the sides of the key wells;
   - M3 (11) for the case screws and the back bolts.

   Press them in flush with the surface, never proud of it: the plate lies directly on this surface (it is a
   **top mount** case), and an insert standing out by even 0.2 mm lifts the plate. If one does, level it with a
   flat file or the iron. The holes are deeper than the inserts: the extra space is for the screw tips.
3. **Stabilizers**: fit them to the PCB now. Their screws are tightened from under the PCB.
4. **Plate + PCB + switches**, one unit: lay the plate on the PCB (the stabilizers come up through their
   openings), then push the switches through the plate into the hot-swap sockets: the four corners first,
   then all the others, supporting the PCB under each socket as you press. The PCB now hangs from the switches;
   nothing else holds it.
5. **Top frame**: join the two halves with the dowel pins, lay the frame face down, and put the unit in: plate
   face down on the frame's underside, switches in the key wells. Fasten the plate with 6 M2 × 5 screws through
   its ears (4 at the front, 1 per side): they are all outside the PCB, so a 1.5 mm hex key reaches them. From
   now on the plate also holds the two halves of the frame together.
6. **Bottom**: join the two halves with the dowel pins (a drop of glue if you like). Measure the length: it must
   be 377.4 mm. If it is more than 1 mm short, the plate's side ears may not fit their pockets: reprint with the
   corrected scale.
7. **Close**: lower the bottom straight down onto the frame (the USB-C port and the headset jack enter their windows
   from above, the plate's ears drop into their pockets), then fasten it with the M3 screws: 8 × M3 × 12
   (front and sides) and 3 × M3 × 20 (the back ones: they go through the PCB's large holes and the plate's back
   tabs, clamping the back of the plate against the frame). Some holes are up to 21 mm deep and tilted by 8°: you
   need a long 2.5 mm hex key (1/4" screwdriver bits do not fit).
8. Turn the keyboard over, fit the keycaps, and stick on the Ø 12 mm rubber feet.

At the back, through the windows, you will find (left and right as seen from the typing position):
- the USB-C port;
- further right, the 3.5 mm headset jack (headphones / headset with microphone);
- the red LED (Caps Lock), left of the USB-C port.

The LED is under the PCB and faces the bottom half: you see its reflection in the window from behind, not
from your typing position. To see it from the front you would need a side-firing LED, which means a different PCB.

You press the BOOT button from below with a paperclip, through the small hole in the bottom half (a guide
leads it to the button). To reach the underside of the PCB, undo the 11 M3 screws and lift the bottom off:
everything else stays together on the top frame.

## 6. How the circuit is checked

Nothing here has been built yet, so the checking relies on four things. The last three run on every `make`:

1. **Circuits taken from documents that exist.** The RP2040's is Raspberry Pi's own minimal design (the Pico's), with
   the crystal Raspberry Pi qualified for the chip. The hub, the regulator, the switch and the amplifier follow the
   application circuits in their datasheets. The HS-100B's datasheet gives no capacitor values: they come from C-Media's
   reference design for the CM108B, the same family, compared with the open
   [HS100B evaluation board](https://github.com/k0swe/hs100b-eval) by Chris Keller.
2. **KiCad's own checks**, at every severity: ERC on the schematic (`erc-kicad.txt`) and DRC on the PCB
   (`drc-kicad.txt`), both with no errors and no warnings.
3. **Pin-by-pin consistency** between the circuit as written, the PCB and the schematic, and at least 0.3 mm between the
   pads of any two parts: `consistency-check.txt`.
4. **Datasheet tests**, 50 of them, each citing the page it is based on: `datasheet-checks.txt`. They know the parts,
   not this board, and they also judge the layout, from the copper measured on the finished PCB (test G01: distance of
   every decoupling capacitor, length and skew of the USB pairs, clamps close to their connectors). One gives a warning,
   Q04, and it is expected: three supply pins of the RP2040 share a neighbour's capacitor, because the matrix lines leave
   no room for one of their own.

The circuit and the tests have the same author, so a misunderstood datasheet could be in both: a pair of fresh eyes is
still worth a lot before ordering. To review the circuit, open `kicad/schematic/` in KiCad.

## 7. How the case is checked

An **automatic fit check** (`3-case-3d-print/fit-check.txt`, redone on every `make`) models everything that goes
inside the case from the datasheet dimensions and compares it with the printed pieces, read back from the exported
STL/STEP files:

- **collisions**, with at least 0.3 mm of clearance: PCB, every component under the board with its height, hot-swap
  sockets, switch pins, stabilizer screws, plate, keys at rest and pressed;
- **both plates**, FR4 and 3D-printed: an opening on every switch and stabilizer, the thickness where the switches clip
  in (1.4–1.6 mm) and under the screws, the ribs clear of the PCB and of the stabilizers' feet and wires, the two
  printed halves going in without touching;
- **assembly**: the path the PCB, plate and top frame follow while they are lowered into place;
- **ports**: a bulky USB-C plug (13 × 7.5 mm), a 3.5 mm plug up to 9 mm across, the LED visible from behind, BOOT
  hole clear to the button;
- **screws**: where the head rests, where the tip ends, how many millimetres of thread engage the insert, how much
  plastic surrounds each insert;
- **walls**: thickness measured at about 400,000 points (minimum 1.2 mm; below 0.8 mm is an error);
- **printing**: overhangs, bridges and ledges in the print orientation; size against the bed.

It reports 0 errors and three warnings: two 7–8 mm² ledges at 50° under the rear corners, which print without
supports, and a 0.93–0.99 mm spot at the floor of the headset-jack window. Print the bottom with at least
3 perimeters so that spot is solid.

One limitation would need a different PCB to fix: the status LED sits under the PCB facing the bottom, so from the
typing position you see its reflection in the rear window, not the LED itself.

## 8. What still needs checking on the real thing

Before ordering 5 boards, it is wise to order 2.

- **Component rotations** in the JLCPCB preview: look at them one by one (see §1).
- **RP2040 bring-up**: on the first board, check 1.1 V across C12 and that the RPI-RP2 drive appears on its own (the
  flash is empty). If it does not, the crystal is the usual suspect: look at its rotation in the preview. With an
  oscilloscope, look at C12 again while typing and playing music (steady 1.10 V, no ringing). Once the firmware is in,
  check that the keyboard still enumerates after a cold start with the cable plugged into the computer, and run it for
  a day.
- **Plate openings for the stabilizers**: 7 × 16 mm, wider than the Cherry standard. In theory they work
  with any screw-in stabilizer, but they have not been tested. The ribs of the 3D-printed plate stay 0.5 mm away from
  the feet and the wire of a Cherry stabilizer (checked against its 3D model); another make may be a little larger, so
  lay the printed plate over the stabilizers before you push in the switches: it must not rest on them.
- **Case tolerances** (0.5 mm around the keys and at the front and back of the PCB, 1 mm at its sides, 0.5 mm
  between the rear bosses and the PCB's 7.4 mm holes,
  0.6 mm around the plate's ears): they depend on the printer. That is why you should print a test corner
  first (§5).
- **Plate flush on the frame**: the M2 inserts must not stand proud of the frame's underside (§5).
- **Layout**: no autorouter. Every track is designed, as coordinates in `source/pcb/route_*.py`. The parts and nearly all
  the signals are on the bottom layer; the top layer is one ground plane, cut only by the four matrix rows and by five
  short links of 3.3 V and VBUS. These are its numbers, computed from the geometry and not yet measured on a
  real board:
  - the USB high-speed pair (480 Mbit/s, from the USB-C port through the ESD chip to the hub) is 15–16 mm long, on one
    layer, with no vias and 0.8 mm of difference between its lines, and has about 96 Ω where they run side by side. The
    two 12 Mbit/s pairs, to the RP2040 and to the sound chip, are drawn in the same way;
  - the ground plane is whole under 98 % of the high-speed pair, under at least 95 % of the other two, and under all of the
    flash, crystal, microphone, line and headphone tracks;
  - 3.3 V reaches the RP2040's pins through at most 0.13 Ω and VBUS reaches the sound card's switch through 0.08 Ω: a loss
    of about 15 mV at the most.
- **Sound card**: designed from the datasheets, not tested yet. The HS-100B is rated −15 to 70 °C. The microphone bias
  (1.2 kΩ + 2.2 kΩ) suits phone headsets; try a couple of headsets. Very sensitive in-ear earphones may hiss slightly at
  0 dB gain: close JP3 (−6 dB). The firmware turns the amplifier off when it sees the USB 5 V start to fall, before the
  sound chip loses its supply: unplug the keyboard while listening and check there is no click.
- **USB hub**: the CH334P always announces itself as self-powered (this package has no pin to say otherwise) and declares 100 mA, while the board should draw about 100 mA idle and a little over 200 mA with 16 Ω headphones at full volume (estimates from the datasheets). Fine on a computer's port; avoid phones, tablets and bus-powered hubs. Check on the first board what the computer sees (macOS: System Information → USB; Linux: `lsusb -v`): the hub, the RP2040 (100 mA) and the sound chip (100 mA).
- **Matrix**: the firmware waits for the rows to settle after each column (a patch to RMK, `source/firmware/patch_rmk.py`); still, try every key and a few chords in Vial's matrix tester and look for a key that shows up in the next column.
- **Hot-plug**: the instant the cable goes in, its inductance rings with the board's capacitors and VBUS overshoots. The
  part with the lowest limit is the sound card's switch (6 V). A surge clamp and 6.9 µF damped by 1 Ω keep the peak at
  5.0–5.7 V in simulation with ordinary ports and cables; a charger at 5.5 V on a very short, thick cable would still
  reach 6.9 V for a few microseconds. If you have an oscilloscope, plug the board in a dozen times with the probe on VBUS
  (TP6).
- **Headset jack**: its four contacts were matched to the drawing of a near-identical jack (the maker's drawing
  does not name them). Before ordering many boards, check one loose PJ-320D-4A with a meter and a 4-pole plug:
  pad S = sleeve, R2 = ring 2, R1 = ring 1, T = tip.
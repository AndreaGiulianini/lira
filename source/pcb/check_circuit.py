#!/usr/bin/env python3
"""check_circuit.py - independent electrical rule check of Lira's netlist.

Usage:  python3 check_circuit.py netlist.json [another.json ...]
Exit status is 1 if any check FAILs (WARN and SKIP do not change the exit status).

Standard library only.  Every rule comes from a component's datasheet or from the USB specifications (SRC names the
document and the page; the documents themselves are not in the repository).  Parts are recognised by value, LCSC code,
footprint and pin names, never by reference designator: the script knows the components, not this board.

  N00 N01      the netlist itself: consistency, floating pins, shorted parts
  Q01-Q14      RP2040 and its minimum circuit: pins, ground, supplies, decoupling, core, crystal, flash, BOOT, RUN,
               SWD, USB, 3.3 V budget, GPIO nets and levels
  L01-L03 P01  3.3 V regulator (AP2112K), the power rails
  U01-U03      USB-C receptacle, ESD array, the way of the USB data lines through the hub
  H01-H03      USB hub (CH334P)
  A01-A07      USB codec (HS-100B), its microphone path and quiet capacitors
  A11-A14      headphone amplifier (PAM8908)
  S01-S03      load switch of the sound card's 5 V (TPS22919)
  J01          headset jack (PJ-320D-4A), CTIA
  V01 V02      VBUS surge protection and hot-plug damping; VBUS sense divider
  G01          copper path lengths measured on the routed board
  D01 R01 T01  status LED, buttons, test points
  K01-K03      key matrix; the pin map the firmware is built from

Netlist format (written by pcb/verify_netlist.py):
  {"parts": {REF: {"value", "footprint", "lcsc", "dnp", "note",
                   "pins": {PIN: {"name", "net"}}}},
   "nets": {NET: [[REF, PIN], ...]},
   "matrix": {"rows", "cols", "status_led", "sound"},   pin names used by the firmware (optional)
   "layout": [{"kind", "net", "from", "to", "mm", "vias"}, ...]}   (optional)
A pin with "net": null is unconnected.

Result levels:
  PASS  requirement met
  FAIL  a datasheet requirement or a wiring rule is violated (exit status 1)
  WARN  a datasheet recommendation is not followed, or something that depends on
        layout / firmware / assembly and cannot be proven from the netlist
  SKIP  the check does not apply to this netlist (part not present)
"""

import json
import math
import re
import sys
from collections import defaultdict, deque

PASS, FAIL, WARN, SKIP = "PASS", "FAIL", "WARN", "SKIP"

# ----------------------------------------------------------------------------
# Sources (document, PDF page, section)
# ----------------------------------------------------------------------------
SRC = {
    "VBUS_prot": "SMF5.0A_C2857263.pdf (unidirectional TVS, SOD-123FL: VRWM 5.0 V, VBR 6.4-7.0 V at 10 mA, IR <= 200 uA "
                 "at VRWM, VC 9.2 V at IPP 21.7 A 10/1000 us, 200 W); USB 2.0 7.2.4.1 (at most 10 uF on VBUS at attach); "
                 "USB Type-C 2.0 4.4 / Table 4-2 (vSafe5V 4.75-5.5 V); TPS22919_C2149796.pdf p.4 (VIN abs max 6 V); "
                 "AP2112.pdf p.3 (VIN abs max 6.5 V); RC snubber damping of an LC input (R. D. Middlebrook, 'Design "
                 "techniques for preventing input-filter oscillations', 1978: damping capacitor several times the one "
                 "damped, resistor near the characteristic impedance)",
    "VBUS_sense": "rp2040-datasheet.pdf 4.9 p.557-560 (ADC: GPIO26-29 = ADC0-3, input range 0-ADC_AVDD, 12 bit), "
                  "Table 625 p.616 (pad voltage <= IOVDD + 0.5 V abs max); USB Type-C 2.0 Table 4-2 (vSafe5V max 5.5 V)",
    "layout": "Hardware design with RP2040 2.1.2 p.7 (decoupling close to the power pins), 2.1.3 p.8 (1 uF close to "
              "VREG_IN and VREG_OUT), 2.3 p.9-10 (crystal: keep the tracks short), 2.4.1 p.11 (27 Ohm close to the "
              "RP2040); rp2040-datasheet.pdf 2.10.1 p.156 (the regulator's 1 uF close to its pins); "
              "PAM8908_C33233.pdf p.8-9 (2.2 uF within 5 mm of PVDD); USB 2.0 Table 7-9 (full-speed edges of 4-20 ns: "
              "150 mm of track, 1.7 ns there and back, are electrically short), 7.1.3 (cable skew <= 100 ps: 3.8 mm of "
              "track are 22 ps); ESD clamps between the connector and the circuit they protect "
              "(usblc6.pdf p.5-6)",
    # WCH CH334P (LCSC C5373042), CH334_C5373042.pdf = CH334/CH335 datasheet V2.91 (Chinese)
    "CH_pins": "CH334_C5373042.pdf p.2 Fig.1-1 / CH334_C5373042-p2-pinout.png (CH334P QFN-16: 1 XO, 2 XI, "
               "3 DM4, 4 DP4, 5 DM3, 6 DP3, 7 DM2, 8 DP2, 9 DM1, 10 DP1, 11 DMU, 12 DPU, 13 RESET#/CDP, "
               "14 PGANG, 15 V5, 16 VDD33, 0 = exposed pad = GND), p.3 Table 1-1 (CH334P: no over-current / "
               "power-switch pins), p.4-5 Table 1-3 (pin functions)",
    "CH_power": "CH334_C5373042.pdf p.4 Table 1-3 (V5: 5 V or 3.3 V input, 1 uF or more; VDD33: LDO output "
                "and 3.3 V input, 0.1 uF + 10 uF or 1 uF; GND pad), p.19 4.1 (abs max V5 5.5 V, VDD33 4.0 V), "
                "p.19 4.2 (V5 4.5-5.0-5.25 V with the internal LDO, 3.15-3.5 V without; LDO external load "
                "<= 20 mA), p.26 6.1 (bus-powered application: V5 from the upstream VBUS, C1 1 uF, "
                "C2 0.1 uF + C8 10 uF on VDD33), p.28 6.4 (embedded hub: V5 = VDD33 = on-board 3.3 V suggested)",
    "CH_xtal": "CH334_C5373042.pdf p.1 (crystal oscillator with built-in capacitors), p.4 Table 1-3 (XI/XO: "
               "12 MHz crystal, 24 MHz only on the CH334X), p.26 6.1 (XI and XO have ~16 pF built in: no "
               "external load capacitors), p.27 6.2 (crystal-free option only on parts ordered with it: "
               "XO open and XI to GND)",
    "CH_cfg": "CH334_C5373042.pdf p.4 Table 1-3 (RESET#/CDP: internal pull-up, active low, leave fully "
              "floating when no reset is needed), p.10-11 3.2 (internal power-on reset; ~25 kOhm pull-up; "
              "Table 3-2: low = reset, driven high at power-up = CDP on and low-power sleep off, open = default), "
              "p.5 (PGANG: internal pull-up configuration input during reset, status output afterwards; pull-"
              "down only through a resistor)",
    "CH_usb": "CH334_C5373042.pdf p.1 (USB 2.0 hub: upstream HS/FS with a built-in 1.5 kOhm pull-up, "
              "downstream ports with built-in host pull-downs), p.4 Table 1-3 (DPU/DMU upstream D+/D-, DPn/DMn "
              "downstream port n), p.19 4.1 (USB pins -0.4..VDD33+0.4 V), p.29 6.5 (ESD protection advised on "
              "every USB signal)",
    # C-Media HS-100B (LCSC C371351), HS-100B_C371351.pdf = datasheet v1.0 (27 Sep 2013).  It gives no capacitor values;
    # those are the reference design's of the CM108B, the same family with the same regulators and references (application
    # notes v1.50; demo board v1.33 sheet 4), and of the open HS100B evaluation board by C. Keller (rev 4, CC-BY-4.0)
    "HS_power": "HS-100B_C371351.pdf p.6-7 4.3 (12/36 DVSS, 25/33 AVSS, 29/34 AVDD 5 V, 35 DVDD 5 V; 7 DREG18 1.8 V, "
                "8 DREG33 3.3 V up to 40 mA, 39 AREG36 3.6 V regulator outputs; 27 VREF 'connecting to external "
                "decoupling capacitor'; 31 LOBS 1.75 V), p.15 7.1-7.2 (supplies 4.5-5.0-5.5 V, abs max 6 V; 37.25 mA, "
                "1.58 mA in suspend; -15 to 70 C); CM108B application notes v1.50 p.8 3.4 (1 uF on DREG18, 0.1 uF on "
                "DREG33), p.25 (10 uF on the 3.6 V output) and demo board v1.33 sheet 4 (beads to DVDD / AVDD, 4.7 uF + "
                "0.1 uF; VREF and LOBS 10 uF); HS100B evaluation board (4.7 uF + 0.1 uF on each supply, VREF 4.7 uF)",
    "HS_cfg": "HS-100B_C371351.pdf p.6-7 (MODE, PWRSEL, MSEL: 'DI, ST', no internal pull; 'H: Pull Up to 3.3V; L: Pull "
              "Down to Ground'; TEST: internal pull-down, 'Pull Low for Normal Operation'), p.13 6.2 (mode table: MODE "
              "low = playback + recording, with PWRSEL high bus-powered at 100 mA)",
    "HS_usb": "HS-100B_C371351.pdf p.7 (43 USBDP, 44 USBDM), p.15 (analog pins -0.3..3.96 V); 22 Ohm in both lines on the "
              "CM108B demo board v1.33 (R4/R66) and on the HS100B evaluation board (R4/R5); CM108B application notes "
              "v1.50 p.9 3.5 (series resistors for PHY impedance matching; no external pull-up on D+)",
    "HS_audio": "HS-100B_C371351.pdf p.6 (26 VBIAS 3 V, 28 MICIN 10 kOhm, 30 LOL / 32 LOR line out, 31 LOBS 1.75 V), p.15 "
                "(analog pins -0.3..3.96 V), p.16 7.3 (DAC 0.995 Vrms into 10 kOhm, THD+N -72 dB, SNR 93 dB; ADC THD+N "
                "-84 dB, SNR 90 dB, response from 100 Hz); HS100B evaluation board (VBIAS - 2.2k - 4.7 uF - 1.2k - "
                "microphone); Android wired headset specification (microphone bias 1.8-2.9 V through 2.2 kOhm)",
    "MICROPHONIC": "TI Precision Hub, 'Stress-induced outbursts: microphonics in ceramic capacitors', parts 1 and 2 (a tap on "
                   "the board becomes a voltage across an X7R capacitor; tantalum recommended instead, C0G beside it), Murata "
                   "FAQ on the piezoelectric effect of barium titanate, the X5R / X7R dielectric. C7171 (tantalum, A case, 10 uF 16 V): the bar "
                   "marks the positive end = pad 1; HS-100B_C371351.pdf p.6 (VREF and LOBS 1.75 V, VBIAS 3 V)",
    # Diodes PAM8908JER (LCSC C33233), PAM8908_C33233.pdf = DS44687 rev 4-2 (August 2024)
    "PAM_pins": "PAM8908_C33233.pdf p.1-2 (U-QFN3030-16: 1 INL-, 2 INL+, 3 INR+, 4 INR-, 5 OUTR, 6 G0, 7 G1, 8 HPVSS, "
                "9 CAP-, 10 PGND, 11 CAP+, 12 HPVDD, 13 EN, 14 PVDD, 15 SGND, 16 OUTL), p.3 (PVDD 2.5-5.5 V, abs max 6 V), "
                "p.8 (2.2 uF within 5 mm of PVDD), p.9 (pad to PGND's ground or floating, never a supply; SGND to the "
                "headphone ground pin)",
    "PAM_cp": "PAM8908_C33233.pdf p.2 (HPVDD and HPVSS are made inside), p.3 and p.8 (flying capacitor, HPVDD and HPVSS "
              "capacitors typically 1 uF, the last two at least equal to the first), p.2 application circuit (2.2 uF)",
    "PAM_in": "PAM8908_C33233.pdf p.2 (single-ended: signal into INL- / INR-), p.8 (input capacitors block the source's DC; "
              "fc = 1 / (2 pi RIN CIN); RIN 26.4 / 19.8 / 16.5 / 13.2 kOhm at -6 / 0 / 3 / 6 dB)",
    "PAM_ctl": "PAM8908_C33233.pdf p.3 (EN, G0, G1 -0.3..PVDD+0.3 V), p.4 (VIH 1.4 V, VIL 0.6 V; start-up 0.4 ms), p.8 "
               "(G0/G1 -> -6 / 0 / 3 / 6 dB), p.9 ('Activate the PAM8908 after all audio sources have been activated and "
               "their output voltages have settled. On power-down, deactivate the PAM8908 before deactivating the audio "
               "input source'); rp2040-datasheet.pdf Table 625 p.616 (VOH >= 2.62 V, VOL <= 0.5 V), Table 614 p.612 "
               "(GPIO pulled down at reset)",
    # TI TPS22919DCKR (LCSC C2149796), TPS22919_C2149796.pdf = SLVSEN5B
    "TPS_on": "TPS22919_C2149796.pdf p.3 (ON: active high, do not leave floating), p.4 (ON VIH >= 1 V, "
              "VIL <= 0.35 V, abs max 6 V), p.5 (ON leakage <= 100 nA; smart pull-down 530 kOhm while ON <= "
              "VIL), p.13 8.3.1 (the smart pull-down exists only once VIN is applied); rp2040-datasheet.pdf Table 625 "
              "p.616 (VOH >= 2.62 V)",
    "TPS_pins": "TPS22919_C2149796.pdf p.3 (DCK SC-70-6: 1 IN, 2 GND, 3 ON 'do not leave floating', 4 NC "
                "'leave floating', 5 QOD, 6 VOUT), p.4 (abs max VIN/VOUT/VON/VQOD 6 V; VIN 1.6-5.5 V; IMAX "
                "1.5 A), p.5 (RON 89 mOhm at 5 V; tON 1.95 ms and 3.2 mV/us at 5 V), p.17 10 (CIN 1 uF usually "
                "sufficient)",
    "TPS_qod": "TPS22919_C2149796.pdf p.3 (QOD: resistor to VOUT, tied to VOUT, or floating = no discharge), "
               "p.13-14 8.3.3 + Table 2 (ON low: VOUT to GND through RPD,QOD (24 Ohm) + RQOD; tFALL = 2.2 * "
               "(RDIS || RL) * CL), p.5 (RPD,QOD 24 Ohm), p.6 (tFALL 0.4 ms with 10 uF)",
    # Hroparts PJ-320D-4A (LCSC C95562): drawing only
    "JACK": "PJ-320D-4A_C95562.pdf p.1 / PJ-320D-4A_C95562-p1.png (PJ-320D-A schematic: pin 1 = the long "
            "contact reaching the jack opening = sleeve; pins 4 / 3 / 2 = contacts at 3.20 / 6.20 / 10.20 mm "
            "from the front face = ring 2 / ring 1 / tip; pad 1 at 11.30 mm on the other side; 0.5 A 30 V); "
            "KiCad footprint Jack_3.5mm_KoreanHropartsElec_PJ-320D-4A_Horizontal: pads R2 / R1 / T / S sit "
            "on the drawing's pads 4 / 3 / 2 / 1; CTIA headset plug (tip L, ring 1 R, ring 2 GND, sleeve MIC) "
            "- convention, not in the datasheet; PAM8908_C33233.pdf p.2, p.9 (outputs, SGND)",
    "AP_pins": "C51118.pdf (AP2112) p.2 (SOT25 pins: 1 VIN, 2 GND, 3 EN, 4 NC, 5 VOUT; typical "
               "application CIN = COUT = 1 uF), p.1 (stable with 1.0 uF ceramic)",
    "AP_limits": "C51118.pdf (AP2112) p.3 (abs max VCC 6.5 V, recommended VIN 2.5-6.0 V), "
                 "p.8 (AP2112-3.3: VOUT 3.3 V +-1.5 %, dropout 250 mV typ at 600 mA, "
                 "VEN high >= 1.5 V, low <= 0.4 V, EN pull-down 3 MOhm)",
    "USBC": "C165948.pdf (HRO TYPE-C-31-M-12) p.1 pin table (A1/B1/A12/B12 GND, A4/A9/B4/B9 VBUS, "
            "A5 CC1, B5 CC2, A6/B6 DP, A7/B7 DN, A8/B8 SBU; 5 A / 20 V rating); "
            "USB Type-C specification (sink: Rd = 5.1 kOhm +-10 % on each CC)",
    "USBLC6": "usblc6.pdf p.1 Fig.1 (SOT23-6L: 1 I/O1, 2 GND, 3 I/O2, 4 I/O2, 5 VBUS, 6 I/O1), "
              "p.2 (VBR VBUS-GND 6 V min, leakage 150 nA at 5.25 V), p.5-6 (place next to the "
              "connector, short tracks), p.9 Fig.18 (100 nF on VBUS)",
    "LED_red": "C2286.pdf (KT-0603R) p.3 (IF max 25 mA, VF 1.8-2.4 V at 20 mA, VR 5 V), "
               "p.4 (VF bins 1.9-2.0 V)",
    "D4148": "C81598.pdf (1N4148W) p.1 (PINNING: 1 cathode, 2 anode; VR 75 V, IF(AV) 150 mA, "
             "VF <= 0.715 V at 1 mA)",
    "TACT": "C318884.pdf (TS-1187A) p.1 (circuit diagram: two pairs of neighbouring pins, each pair joined inside, "
            "the contact between the pairs; 50 mA 12 VDC; the drawing does not number the pins)",
    # Raspberry Pi RP2040 (LCSC C2040) and its minimum circuit.  The three Raspberry Pi documents print
    # their own page numbers, one less than the PDF page: p. below = printed page.  rp2040-datasheet.pdf = RP2040
    # Datasheet build 2025-02-20 (3184e62); hardware-design-with-rp2040.pdf = build 2026-08-20; pico-datasheet.pdf =
    # build 2026-07-03.  W25Q128JV.pdf = Winbond rev F 2018-03-27 (printed page = PDF page - 1).
    "RP_pins": "rp2040-datasheet.pdf 1.4.2 Table 1 p.11-12 (pin functions; GND 'single external ground connection' "
               "= the central pad; TESTEN 'Factory test mode pin. Tie to GND'), 5.5.2 Tables 614-621 p.612-614 (QFN-56 "
               "numbers 1-56, 57 = GND pad; QSPI_SS = QSPI_CSn, SWDIO = 'SWD'; reset state: pull-down on GPIO, TESTEN, "
               "QSPI_SCLK; pull-up on QSPI_CSn, SWCLK, SWDIO, RUN), 5.1 p.607 (ePad smaller than usual), 5.1.2 "
               "Fig.167 p.608 (recommended footprint: 3.20 mm ePad)",
    "RP_power": "rp2040-datasheet.pdf 2.9 p.150-152 (single 3.3 V supply, Fig.16: IOVDD, USB_VDD, ADC_AVDD and "
                "VREG_VIN on one 3.3 V rail; 'USB_VDD should not be left unconnected'; ADC compromised below 2.97 V), "
                "5.6 Table 634 p.622 (IOVDD / VREG_VIN / ADC_AVDD 1.62-3.63 V, USB_VDD 3.135-3.63 V, DVDD 1.05-1.16 V), "
                "5.5.3.1 Table 622 p.614 (IOVDD abs max 3.63 V); C51118.pdf (AP2112) p.8 (3.3 V +-1.5 %)",
    "RP_decoup": "rp2040-datasheet.pdf 2.9.1-2.9.5 p.151-152 (100 nF close to each IOVDD pin, each DVDD pin, USB_VDD "
                 "and ADC_AVDD; 1 uF close to VREG_VIN), 2.10.1 p.156 ('the regulator must have 1 uF capacitors "
                 "placed close to its input (VREG_VIN) and output (VREG_VOUT) pins'); hardware-design-with-rp2040.pdf "
                 "2.1.2 p.7-8 (100 nF per power pin; pins 48 and 49 share one on the minimal design), 2.1.3 p.8 (1 uF at "
                 "VREG_VIN and VREG_VOUT; small ceramic chip capacitors meet the ESR limits)",
    "RP_vreg": "rp2040-datasheet.pdf 2.9.2 p.151 (VREG_VOUT to DVDD is made off-chip), 2.9.7.1-2.9.7.2 p.152-153 "
               "(single 3.3 V supply; with an external core supply VREG_VOUT stays unconnected, VREG_VIN still powered), "
               "1.4.2 p.12 / 2.10 p.155 (1.1 V at power-on, 100 mA max), 5.6 Table 634 p.622 (DVDD 1.05-1.16 V)",
    "RP_xosc": "rp2040-datasheet.pdf 1.4.2 p.11 (the USB bootloader needs a 12 MHz crystal or clock), 2.16.1 p.216-217 "
               "(1-15 MHz crystals; ABM8-272-T3 recommended, Table 257; crystal and damping resistor tuned for 3.3 V; "
               "other crystals must be tested over temperature), 2.15 p.181 (margin for up to 1000 ppm XOSC error); "
               "hardware-design-with-rp2040.pdf 2.3 p.9-10 (C2 = C3 = "
               "15 pF: 7.5 pF in series + 3 pF parasitic = 10.5 pF for CL 10 pF; ESR <= 50 Ohm and the 1 kOhm series "
               "resistor R5 on XOUT keep the crystal from being over-driven at 3.3 V), 2.3.1 Table 1 p.10; "
               "ABM8-272-T3.pdf (Abracon drawing 456603 rev B, 2024-09-16) page 2 of 9 (12.000 MHz fundamental, +-30 "
               "ppm, +-30 ppm, ESR 50 Ohm max, C0 3 pF max, CL 10 pF, drive 10 uW typ / 200 uW max), page 4 of 9 (pads "
               "1 and 3 crystal, 2 and 4 GND); pico-datasheet.pdf Appendix B Fig.19 p.25 (R14 1K, C16/C17 15p, R15 "
               "not fitted)",
    "RP_flash": "W25Q128JV.pdf 3.1 / 3.3 p.5 (SOIC-8 208-mil: 1 /CS, 2 DO(IO1), 3 /WP(IO2), 4 GND, 5 DI(IO0), 6 CLK, "
                "7 /HOLD(IO3), 8 VCC), 9.1 p.60 (VCC abs max 4.6 V), 9.2 p.60 (VCC 3.0-3.6 V for 133 MHz, 2.7-3.0 V up "
                "to 104 MHz), 9.4 p.62 (ICC <= 25 mA; VIL <= 0.3 VCC, VIH >= 0.7 VCC); rp2040-datasheet.pdf 5.5.2 "
                "Table 616 p.613 (QSPI pins 51-56); hardware-design-with-rp2040.pdf 2.2 p.9 (W25Q128JVS, 16 MB = the "
                "largest the RP2040 supports; QSPI pins wired directly, short), Fig.11 p.13 (SD0 -> DI_IO0, SD1 -> "
                "DO_IO1, SD2 -> /WP_IO2, SD3 -> /HOLD_IO3, C5 100 nF at VCC), 2.6 p.13-14 (03h, 02h, 05h, 06h, 20h)",
    "RP_boot": "rp2040-datasheet.pdf 2.8.1 p.129-130 ('Check if SPI CS pin is tied low (bootrom button), and skip flash "
               "boot if so'; no valid image after 0.5 s -> USB boot), Table 616 p.613 (QSPI_CSn pull-up), 5.5.3.4 "
               "Table 625 p.615-616 (VIL <= 0.8 V at IOVDD 3.3 V; VOH >= 2.62 V at the selected drive current; RPU "
               "50-80 kOhm), Table 614 p.612 (default drive 4 mA); hardware-design-with-rp2040.pdf 2.2 p.9 (R2 10k "
               "pull-up: the flash's /CS must be at its VCC at power-up, DNF on the minimal design; R1 1k to the "
               "USB_BOOT jumper 'allows the QSPI_SS pin to safely over-drive the applied pull-down'); W25Q128JV.pdf "
               "4.1 p.9, 6.5 p.12 (/CS must track VCC at power-up and power-down; a pull-up can be used); "
               "pico-datasheet.pdf Fig.19 p.25 (BOOTSEL: SW1 - R11 1K - QSPI_SS, R4 pull-up not fitted)",
    "RP_run": "rp2040-datasheet.pdf 1.4.2 p.11 (RUN: reset when low; 'if no external reset is required, this pin can "
              "be tied directly to IOVDD'), 2.7 p.128 (RUN low holds the chip in reset), Table 619 p.613 (RUN Digital "
              "In (FT), pull-up); pico-datasheet.pdf 2.1 p.8 (RUN internal pull-up ~50 kOhm; short low to reset)",
    "RP_swd": "rp2040-datasheet.pdf 1.4.2 p.11 (SWCLK / SWDIO: debug access, can download code), Table 618 p.613 "
              "(SWCLK 24, SWDIO 'SWD' 25, both pull-up), 2.8.1 p.130 (code is normally loaded over USB by the boot "
              "ROM); pico-datasheet.pdf 4.8 p.23 (internal pull-ups on SWDIO and SWCLK, nominally 60 kOhm)",
    "RP_usb": "rp2040-datasheet.pdf 1.4.2 p.11 ('A 27 Ohm series termination resistor is required on each pin, but bus "
              "pull-ups and pull-downs are provided internally'), Tables 614 / 620 p.612 / p.614 (USB_DP 47, USB_DM 46, "
              "power domain USB_VDD), Table 626 p.616-617 (USB IO levels), 4.1.2.10 p.394 (VBUS detect / enable / "
              "overcurrent GPIOs optional: 'VBUS detect can be forced in USB_PWR'); hardware-design-with-rp2040.pdf 2.4.1 p.11 "
              "(27 Ohm placed close to the chip; 90 Ohm differential over ground); pico-datasheet.pdf 4.7 p.23, "
              "Fig.19 p.25 (R12/R13 27R)",
    "RP_io": "rp2040-datasheet.pdf 5.5.2.1 Table 614 p.612 (GPIO0-25 Digital IO (FT), GPIO26-29 Digital IO / Analogue, "
             "not FT; drive 2/4/8/12 mA, default 4 mA), 5.5.3.1 Table 622 p.614 (VPIN abs max IOVDD + 0.5 V), 5.5.3.4 "
             "Table 625 p.615-616 (VIH max IOVDD + 0.3 V; VOH >= 2.62 V at the selected drive current, 3.3 V; RPU / "
             "RPD 50-80 kOhm; IIOVDD_MAX = IIOVSS_MAX = 50 mA for all GPIO and QSPI pins together), 5.5.3.5 p.617",
    "RP_budget": "rp2040-datasheet.pdf 2.10 p.155 (core regulator up to 100 mA), Table 625 p.616 (IIOVDD_MAX 50 mA), "
                 "5.7.2 Table 637 p.623 (USB_VDD <= 2.0 mA max, BOOTSEL with USB activity); W25Q128JV.pdf 9.4 p.62 (ICC "
                 "<= 25 mA program / erase); AP2112 datasheet Diodes DS39724 rev 2-2 (June 2017) p.3 (SOT25 theta-JA "
                 "184 C/W, VIN 2.5-6.0 V, TJ <= +150 C, TA -40..+85 C), p.8 (AP2112-3.3: IOUT(MAX) >= 600 mA, dropout "
                 "250 mV typ / 400 mV max at 600 mA)",
    "NETLIST": "netlist structure (no datasheet needed)",
}

# ----------------------------------------------------------------------------
# Raspberry Pi RP2040 QFN-56 (rp2040-datasheet.pdf 5.5.2 Tables 615-621 p.612-614; pad 57 = the GND ePad)
# ----------------------------------------------------------------------------
RP_PINS = {
    1: "IOVDD", 2: "GPIO0", 3: "GPIO1", 4: "GPIO2", 5: "GPIO3", 6: "GPIO4", 7: "GPIO5", 8: "GPIO6", 9: "GPIO7",
    10: "IOVDD", 11: "GPIO8", 12: "GPIO9", 13: "GPIO10", 14: "GPIO11", 15: "GPIO12", 16: "GPIO13", 17: "GPIO14",
    18: "GPIO15", 19: "TESTEN", 20: "XIN", 21: "XOUT", 22: "IOVDD", 23: "DVDD", 24: "SWCLK", 25: "SWDIO", 26: "RUN",
    27: "GPIO16", 28: "GPIO17", 29: "GPIO18", 30: "GPIO19", 31: "GPIO20", 32: "GPIO21", 33: "IOVDD", 34: "GPIO22",
    35: "GPIO23", 36: "GPIO24", 37: "GPIO25", 38: "GPIO26/ADC0", 39: "GPIO27/ADC1", 40: "GPIO28/ADC2",
    41: "GPIO29/ADC3", 42: "IOVDD", 43: "ADC_AVDD", 44: "VREG_VIN", 45: "VREG_VOUT", 46: "USB_DM", 47: "USB_DP",
    48: "USB_VDD", 49: "IOVDD", 50: "DVDD", 51: "QSPI_SD3", 52: "QSPI_SCLK", 53: "QSPI_SD0", 54: "QSPI_SD2",
    55: "QSPI_SD1", 56: "QSPI_SS", 57: "GND",
}
# names other documents / symbols use for the same pin (datasheet Table 616: QSPI_CSn; Table 618: 'SWD'; the
# design guide's schematic: VREG_IN, QSPI_~{SS}; KiCad: GPIO26_ADC0)
RP_ALIASES = {"QSPI_SS": ("QSPI_CSN", "QSPI_SSN", "QSPI_~{SS}", "QSPI_CS"), "SWDIO": ("SWD",),
              "VREG_VIN": ("VREG_IN",), "VREG_VOUT": ("VREG_OUT",), "GND": ("EP", "PAD", "VSS", "EPAD")}
RP_IOVDD = (1, 10, 22, 33, 42, 49)
RP_DVDD = (23, 50)
RP_ADC_AVDD, RP_VREG_VIN, RP_VREG_VOUT, RP_USB_VDD = 43, 44, 45, 48
RP_GND, RP_TESTEN, RP_XIN, RP_XOUT, RP_SWCLK, RP_SWDIO, RP_RUN = 57, 19, 20, 21, 24, 25, 26
RP_USB_DM, RP_USB_DP = 46, 47
RP_QSPI = {"QSPI_SS": 56, "QSPI_SCLK": 52, "QSPI_SD0": 53, "QSPI_SD1": 55, "QSPI_SD2": 54, "QSPI_SD3": 51}
RP_GPIO = {p for p, n in RP_PINS.items() if n.startswith("GPIO")}       # user bank GPIO0-29
RP_ADC = {p for p, n in RP_PINS.items() if "/ADC" in n}                 # GPIO26-29: not fault tolerant (Table 614)
RP_SUPPLY_PINS = set(RP_IOVDD) | set(RP_DVDD) | {RP_ADC_AVDD, RP_VREG_VIN, RP_VREG_VOUT, RP_USB_VDD, RP_GND}
# Table 634 p.622: supply ranges (V); ADC performance compromised below 2.97 V (note c, 2.9.5)
RP_RANGE = {"IOVDD": (1.62, 3.63), "VREG_VIN": (1.62, 3.63), "USB_VDD": (3.135, 3.63), "ADC_AVDD": (1.62, 3.63),
            "DVDD": (1.05, 1.16)}
RP_ADC_GOOD = 2.97
RP_VREG_IMAX = 0.100          # 2.10 p.155
RP_IIOVDD_MAX = 0.050         # Table 625: all GPIO + QSPI sourced current
RP_USB_VDD_MAX = 0.0020       # Table 637: BOOTSEL with USB activity, maximum average
RP_RPU = (50e3, 80e3)         # Table 625 pull-up / pull-down range
RP_VIL, RP_VIH = 0.8, 2.0     # Table 625 at IOVDD = 3.3 V
RP_VOH_MIN, RP_VOL_MAX = 2.62, 0.5          # Table 625 (at the selected drive current)
RP_DRIVE_DEFAULT = 4e-3                     # Table 614
RP_STRAY = 3e-12              # design guide 2.3 p.9: PCB + XIN/XOUT parasitic capacitance assumed
# Abracon ABM8-272-T3 (LCSC C20625731): ABM8-272-T3.pdf page 2 of 9 = RP2040 datasheet Table 257
XTAL_ABM8 = {"f": 12e6, "CL": 10e-12, "ESR": 50.0, "C0": 3e-12, "drive_max": 200e-6, "ppm": 30 + 30 + 5}
# Winbond W25Q128JV, SOIC-8 208-mil / WSON-8 (W25Q128JV.pdf 3.1 / 3.3 p.5) and the RP2040 QSPI pin on each
W25_PINS = {"1": "/CS", "2": "DO(IO1)", "3": "/WP(IO2)", "4": "GND", "5": "DI(IO0)", "6": "CLK", "7": "/HOLD(IO3)",
            "8": "VCC"}
W25_ALIASES = {"/CS": ("CS", "CS#", "NCS", "~{CS}"), "DO(IO1)": ("DO", "IO1", "SO", "DO_IO1", "SO/IO1"),
               "/WP(IO2)": ("WP", "IO2", "/WP", "~{WP}_IO2", "WP/IO2", "/WP/IO2"),
               "DI(IO0)": ("DI", "IO0", "SI", "DI_IO0", "SI/IO0"), "CLK": ("SCK", "SCLK"),
               "/HOLD(IO3)": ("HOLD", "IO3", "/HOLD", "~{HOLD}_IO3", "/HOLD/IO3", "/HOLDOR/RESET(IO3)",
                              "HOLD/IO3", "/RESET(IO3)"),
               "VCC": ("VDD",), "GND": ("VSS",)}
W25_QSPI = {"1": "QSPI_SS", "2": "QSPI_SD1", "3": "QSPI_SD2", "5": "QSPI_SD0", "6": "QSPI_SCLK", "7": "QSPI_SD3"}
W25_VCC = (2.7, 3.6)          # 9.2 p.60 (3.0-3.6 V for 133 MHz)
W25_VCC_ABS = 4.6             # 9.1 p.60
W25_ICC_MAX = 0.025           # 9.4 p.62
AP2112_THETA_JA = 184.0       # SOT25, C/W (DS39724 p.3)
CH334_I_MAX = 0.085           # CH334 datasheet p.28: "maximum power consumption of the HUB chip 85 mA"
AP2112_IOUT = 0.600           # IOUT(MAX) min (p.8)


def rp_norm(s):
    """Pin-name key for the RP2040 / flash tables: norm_pin_name, also ignoring '/', '{', '}'."""
    return re.sub(r"[/{}()]", "", norm_pin_name(s))


def rp_pin_by_name(name):
    """'PIN_26' / 'GPIO26' / 'GP26' / 'GPIO26/ADC0' -> RP2040 pad number, or None."""
    m = re.fullmatch(r"(?:PIN_?|GPIO|GP)(\d+)(?:[/_]ADC\d)?", (name or "").strip().upper())
    if not m:
        return None
    want = "GPIO%d" % int(m.group(1))
    for pad, nm in RP_PINS.items():
        if nm.split("/")[0] == want:
            return pad
    return None


# Other fixed pinouts (datasheets)
USBC_ROLE = {"A1": "GND", "A4": "VBUS", "A5": "CC1", "A6": "D+", "A7": "D-", "A8": "SBU", "A9": "VBUS",
             "A12": "GND", "B1": "GND", "B4": "VBUS", "B5": "CC2", "B6": "D+", "B7": "D-", "B8": "SBU",
             "B9": "VBUS", "B12": "GND"}
USBLC6_ROLE = {"1": "IO1", "2": "GND", "3": "IO2", "4": "IO2", "5": "VBUS", "6": "IO1"}
AP2112_ROLE = {"1": "VIN", "2": "GND", "3": "EN", "4": "NC", "5": "VOUT"}

# WCH CH334P QFN-16 (CH334_C5373042.pdf p.2 Fig.1-1); the exposed pad is "pin 0" in the drawing.
CH334P_PINS = {"1": "XO", "2": "XI", "3": "DM4", "4": "DP4", "5": "DM3", "6": "DP3", "7": "DM2", "8": "DP2",
               "9": "DM1", "10": "DP1", "11": "DMU", "12": "DPU", "13": "RESET#/CDP", "14": "PGANG",
               "15": "V5", "16": "VDD33"}
# C-Media HS-100B LQFP-48 (HS-100B_C371351.pdf p.6-7; the pins not named there are NC)
HS100B_PINS = {str(n): "NC" for n in range(1, 49)}
HS100B_PINS.update({
    "1": "DR", "2": "DW", "3": "SK", "4": "CS", "5": "MUTER", "6": "PWRSEL", "7": "DREG18", "8": "DREG33", "10": "MODE",
    "11": "LEDO", "12": "DVSS", "17": "MUTEP", "19": "LEDR", "20": "TEST", "25": "AVSS", "26": "VBIAS", "27": "VREF",
    "28": "MICIN", "29": "AVDD", "30": "LOL", "31": "LOBS", "32": "LOR", "33": "AVSS", "34": "AVDD", "35": "DVDD",
    "36": "DVSS", "39": "AREG36", "40": "MSEL", "41": "VOLUP", "42": "PDSW", "43": "USBDP", "44": "USBDM", "47": "VOLDN"})
# pins that may stay open: the EEPROM interface, LED and power-switch outputs, buttons with an internal pull-up, NC
HS100B_OPEN_OK = {"DR", "DW", "SK", "CS", "MUTER", "MUTEP", "VOLUP", "VOLDN", "LEDO", "LEDR", "PDSW", "NC"}
HS100B_STRAPS = {"MODE": None, "PWRSEL": None, "MSEL": None, "TEST": "PD"}   # configuration inputs, their internal pull
# Diodes PAM8908 (PAM8908_C33233.pdf p.2); exposed pad separate
PAM8908_PINS = {"1": "INL-", "2": "INL+", "3": "INR+", "4": "INR-", "5": "OUTR", "6": "G0", "7": "G1",
                "8": "HPVSS", "9": "CAP-", "10": "PGND", "11": "CAP+", "12": "HPVDD", "13": "EN", "14": "PVDD",
                "15": "SGND", "16": "OUTL"}
PAM_RIN = {-6: 26.4e3, 0: 19.8e3, 3: 16.5e3, 6: 13.2e3}      # gain in dB -> input resistance (p.8)
PAM_GAIN = {(0, 0): -6, (1, 0): 0, (0, 1): 3, (1, 1): 6}     # (G0, G1) -> gain in dB (p.8)
# TI TPS22919 DCK (TPS22919_C2149796.pdf p.3)
TPS22919_PINS = {"1": "IN", "2": "GND", "3": "ON", "4": "NC", "5": "QOD", "6": "VOUT"}
TPS_RQOD = 24.0               # internal quick-output-discharge resistance (p.5)
TPS_SR = 3.2e3                # turn-on slew rate at VIN = 5 V, V/s (p.5)
# Hroparts PJ-320D-4A: contact per drawing pin number and per KiCad footprint pad name (see SRC["JACK"])
JACK_CONTACT = {"1": "sleeve", "2": "tip", "3": "ring1", "4": "ring2",
                "S": "sleeve", "T": "tip", "R1": "ring1", "R2": "ring2"}
JACK_CTIA = {"tip": "left", "ring1": "right", "ring2": "ground", "sleeve": "mic"}
# tact switches by footprint: the pairs of diagonal pads (lcsc.pretty: pads 1 to 4 at (-3, -1.85), (3, -1.85), (-3, 1.85)
# and (3, 1.85) mm). A terminal joins two neighbours inside the switch, so two diagonal pads are always on both sides of
# the contact, whichever neighbours they are
TACT_DIAGONALS = {"SW-SMD_4P-L5.1-W5.1-P3.70-LS6.5-TL_H1.5": (frozenset("14"), frozenset("23"))}

# Nominal / maximum voltages used for current and level estimates
V_VBUS_NOM, V_VBUS_MAX = 5.0, 5.5          # USB
V_VDD = 3.3                                # AP2112K-3.3
LED_DATA = {"C2286": (2.0, 1.8, 25.0, "LED_red")}   # LCSC code -> (Vf typical, Vf min, IF max mA, source)


# ----------------------------------------------------------------------------
# Value parsing
# ----------------------------------------------------------------------------
_SI = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6,
       "R": 1.0, "r": 1.0, "": 1.0}


def parse_number(text, unit):
    """Parse '10k', '5k1', '4R7', '806k', '2M', '10uF', '22pF', '10uF 16V', '100nF C0G'.  unit: 'R' or 'F'."""
    if text is None:
        return None
    s = re.sub(r"\s+(\d+(\.\d+)?V|C0G|NP0|X[57]R)\b.*$", "", text.strip())   # a rating or a dielectric after the value
    m = re.fullmatch(r"(\d+)([pnuµmkKMRr])(\d+)", s)
    if m:
        return (float(m.group(1)) + float(m.group(3)) / 10 ** len(m.group(3))) * _SI[m.group(2)]
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*([pnuµmkKM]?)\s*(?:F|f|Ω|[Oo]hms?|R)?", s)
    if m:
        mult = m.group(2)
        if unit == "R" and mult == "m":
            return None  # milliohm resistors are not plausible here; refuse to guess
        return float(m.group(1).replace(",", ".")) * _SI[mult]
    return None


def fmt_r(r):
    if r is None:
        return "?"
    if r >= 1e6:
        return "%gM" % (r / 1e6)
    if r >= 1e3:
        return "%gk" % (r / 1e3)
    return "%g" % r


def fmt_c(c):
    if c is None:
        return "?"
    if c >= 1e-6:
        return "%guF" % (c / 1e-6)
    if c >= 1e-9:
        return "%gnF" % (c / 1e-9)
    return "%gpF" % (c / 1e-12)


# ----------------------------------------------------------------------------
# Part classification (never by reference designator)
# ----------------------------------------------------------------------------


def norm_pin_name(s):
    """Pin-name comparison key: case, spaces, dots, underscores and '#' ignored ('N.C.' == 'NC')."""
    return re.sub(r"[\s._#~]", "", (s or "").upper())


def classify(p):
    v = (p.get("value") or "")
    vu = v.upper()
    fp = (p.get("footprint") or "").upper()
    lcsc = (p.get("lcsc") or "").upper()
    pins = p.get("pins", {})
    pin_names = {str(k): (d.get("name") or "").upper() for k, d in pins.items()}
    n = len(pins)
    names = {rp_norm(x) for x in pin_names.values()}
    if lcsc == "C2040" or re.search(r"\bRP2040\b", vu) \
            or (n >= 56 and "QFN-56" in fp and {"QSPISS", "VREGVOUT", "USBVDD", "TESTEN"} <= names):
        return "rp2040"
    if lcsc == "C97521" or re.search(r"\bW25Q\d+", vu) \
            or (n == 8 and {"CS", "CLK", "VCC", "GND"} <= names and ("DIIO0" in names or "IO0" in names)):
        return "flash"
    if lcsc == "C165948" or "TYPE-C" in fp or "USB_C" in fp or "USB-C" in fp or "USB-C" in vu \
            or ("A5" in pins and "B5" in pins and "A4" in pins):
        return "usbc"
    if "USBLC6" in vu or lcsc == "C7519":
        return "esd"
    if lcsc == "C5373042" or re.search(r"\bCH33[45]", vu):
        return "hub"
    if lcsc == "C371351" or re.search(r"\bHS-?100B\b", vu):
        return "codec"
    if lcsc == "C33233" or "PAM8908" in vu:
        return "hpamp"
    if lcsc == "C2149796" or "TPS22919" in vu:
        return "loadsw"
    if lcsc == "C95562" or "PJ-320D" in vu or "PJ-320D" in fp:
        return "jack"
    if "AP2112" in vu or lcsc == "C51118":
        return "ldo"
    if lcsc == "C81598" or "1N4148" in vu:
        return "mdiode"
    if lcsc in ("C2857263", "C193402") or re.search(r"\bSM[AFB]J?5\.0A\b", vu):
        return "tvs"
    if lcsc in ("C19224", "C5158048") or "PESD5V0" in vu:
        return "clamp"
    if "CRYSTAL" in fp:
        return "xtal"
    if lcsc == "C2286" or "LED" in fp or "LED" in vu:
        return "led"
    if lcsc in ("C2803348", "C41430893", "C49352235") or "HOTSWAP" in fp or "SWITCH_KEYBOARD" in fp:
        return "key"
    if lcsc == "C318884" or "SW-SMD_4P" in fp or "SW_PUSH" in fp or "TACT" in fp or "TS-1187" in vu:
        return "tact"
    if "JUMPER" in fp or "JUMPER" in vu:
        return "jumper"
    if "TESTPOINT" in fp or "TESTPOINT" in vu or "TEST_POINT" in fp:
        return "tp"
    if re.search(r"RESISTOR|(^|:)R_\d{4}", fp):
        return "res"
    if re.search(r"CAPACITOR|(^|:)C_\d{4}", fp):
        return "cap"
    if re.search(r"INDUCTOR|(^|:)L_\d{4}", fp):
        return "ind"
    return "other"


def led_params(p):
    """(Vf typ, Vf min, IF max, source, generic?) of a LED; a red LED is assumed for an unknown part."""
    lcsc = (p.get("lcsc") or "").upper()
    if lcsc in LED_DATA:
        return LED_DATA[lcsc] + (False,)
    return (2.0, 1.8, 20.0, "LED_red", True)


# ----------------------------------------------------------------------------
# Netlist model
# ----------------------------------------------------------------------------
class Netlist:
    def __init__(self, data):
        self.data = data
        self.parts = data["parts"]
        self.nets = data["nets"]
        self.kind = {ref: classify(p) for ref, p in self.parts.items()}
        self.members = defaultdict(list)       # net -> [(ref, pin)] fitted parts only
        self.members_all = defaultdict(list)   # including DNP parts
        for ref, p in self.parts.items():
            for pin, pd in p["pins"].items():
                net = pd.get("net")
                if net is None:
                    continue
                self.members_all[net].append((ref, str(pin)))
                if not p.get("dnp"):
                    self.members[net].append((ref, str(pin)))
        self.rp = next(iter(self.fitted("rp2040")), None)
        self.labels = {}
        self._roles()

    # --- basic access ------------------------------------------------------
    def refs(self, kind):
        return [r for r, k in self.kind.items() if k == kind]

    def first(self, kind):
        lst = self.refs(kind)
        return lst[0] if lst else None

    def dnp(self, ref):
        return bool(self.parts[ref].get("dnp"))

    def value(self, ref):
        return self.parts[ref].get("value") or ""

    def net(self, ref, pin):
        pd = self.parts[ref]["pins"].get(str(pin))
        return pd.get("net") if pd else None

    def pin_name(self, ref, pin):
        pd = self.parts[ref]["pins"].get(str(pin))
        return (pd.get("name") or "") if pd else ""

    def pins_of(self, ref):
        return list(self.parts[ref]["pins"].keys())

    def desc(self, ref):
        p = self.parts[ref]
        return "%s (%s%s)" % (ref, p.get("value") or "?", ", DNP" if p.get("dnp") else "")

    def label(self, net):
        if net is None:
            return "<unconnected>"
        role = self.labels.get(net)
        return "%s[=%s]" % (net, role) if role and role != net else net

    def mems(self, net, exclude=None):
        return [(r, p) for r, p in self.members.get(net, []) if r != exclude]

    # --- the RP2040 ------------------------------------------------------------
    def rppin(self, pin):
        """Net of the RP2040's pad `pin`."""
        return self.net(self.rp, pin) if self.rp else None

    def rp_pins_on(self, net):
        """RP2040 pads on `net`."""
        return [int(p) for r, p in self.members.get(net, []) if r == self.rp] if self.rp else []

    def rp_gpio_nets(self):
        """{net: pad} for the connected GPIO pads of the RP2040."""
        return {self.rppin(p): p for p in RP_GPIO if self.rppin(p)}

    def pin_by_role(self, ref, roles, want):
        """pin number of part ref whose datasheet role is `want` (roles: pin -> role)."""
        for pin, role in roles.items():
            if role == want and pin in self.parts[ref]["pins"]:
                return pin
        return None

    def other_end(self, ref, pin):
        """For a 2-pin part: (other pin, other net)."""
        pins = self.pins_of(ref)
        if len(pins) != 2:
            return None, None
        o = pins[0] if pins[1] == str(pin) else pins[1]
        return o, self.net(ref, o)

    def two_pin_parts_on(self, net, kinds, exclude=None):
        """[(ref, pin, other_net)] for fitted 2-pin parts of the given kinds touching `net`."""
        out = []
        for ref, pin in self.members.get(net, []):
            if ref == exclude or self.kind[ref] not in kinds or len(self.pins_of(ref)) != 2:
                continue
            o, onet = self.other_end(ref, pin)
            out.append((ref, pin, onet))
        return out

    def resistors_between(self, a, b):
        return [(ref, parse_number(self.value(ref), "R"))
                for ref, pin, onet in self.two_pin_parts_on(a, ("res",)) if onet == b]

    def caps_between(self, a, b):
        return [(ref, parse_number(self.value(ref), "F"))
                for ref, pin, onet in self.two_pin_parts_on(a, ("cap",)) if onet == b]

    # --- diode / LED polarity helpers ----------------------------------------
    def diode_ak(self, ref):
        """(anode pin, cathode pin, assumed) using pin names K/A, else SOD-123/LED convention 1=K 2=A."""
        pins = self.pins_of(ref)
        names = {p: self.pin_name(ref, p).upper() for p in pins}
        a = [p for p, n in names.items() if n in ("A", "ANODE", "+")]
        k = [p for p, n in names.items() if n in ("K", "C", "CATHODE", "-")]
        if len(a) == 1 and len(k) == 1:
            return a[0], k[0], False
        if "1" in pins and "2" in pins:
            return "2", "1", True
        return None, None, True

    # --- role nets -----------------------------------------------------------
    def _roles(self):
        """Find the power rails: GND and VBUS from the receptacle, VDD (3.3 V) from the RP2040's IOVDD, VAUD (the sound
        card's switched 5 V) from the TPS22919's output."""
        u = self.first("usbc")

        def receptacle(role):
            return next((self.net(u, p) for p, r in USBC_ROLE.items() if r == role and self.net(u, p)), None) if u else None
        self.gnd = receptacle("GND") or self.rppin(RP_GND)
        self.vbus = receptacle("VBUS")
        self.vdd = self.rppin(RP_IOVDD[0])
        self.ldo_main = next((r for r in self.fitted("ldo") if self.vdd and self.net(r, "5") == self.vdd), None)
        self.vaud = next((self.net(s, "6") for s in self.fitted("loadsw") if self.vbus and self.net(s, "1") == self.vbus
                          and self.net(s, "6") not in (None, self.vbus, self.gnd)), None)
        for net, role in ((self.gnd, "GND"), (self.vbus, "VBUS"), (self.vdd, "VDD"), (self.vaud, "VAUD")):
            if net is not None:
                self.labels.setdefault(net, role)

    def power_nets(self):
        return {n: r for n, r in ((self.gnd, "GND"), (self.vbus, "VBUS"), (self.vdd, "VDD"), (self.vaud, "VAUD")) if n}

    def supply_of(self, net):
        """The rail that feeds `net`, directly or through one ferrite bead: (rail or None, bead or None)."""
        if net is None or net == self.gnd:
            return None, None
        if net in self.power_nets():
            return net, None
        for ref, _, onet in self.two_pin_parts_on(net, ("ind",)):
            if onet in self.power_nets() and onet != self.gnd:
                return onet, ref
        return None, None

    # --- helpers for the IC checks ---------------------------------------------
    def fitted(self, kind):
        return [r for r in self.refs(kind) if not self.dnp(r)]

    def extra_pins(self, ref, table):
        """Pins of `ref` that are not in the datasheet pin table (exposed pad, mounting pads)."""
        return [p for p in self.pins_of(ref) if p not in table]

    def name_mismatches(self, ref, table, aliases=None):
        """['pin p named X, datasheet Y', ...] for named pins that disagree with the datasheet table."""
        out = []
        aliases = aliases or {}
        for p, want in table.items():
            if p not in self.parts[ref]["pins"]:
                out.append("pin %s missing from the symbol (datasheet: %s)" % (p, want))
                continue
            got = self.pin_name(ref, p)
            if not got or got in ("~",):
                continue
            ok = {norm_pin_name(want)} | {norm_pin_name(a) for a in aliases.get(want, ())}
            if norm_pin_name(got) not in ok:
                out.append("pin %s is named '%s' in the netlist but the datasheet has %s" % (p, got, want))
        return out

    def cap_list(self, net, other=None):
        """[(ref, farad)] capacitors from `net` to `other` (default GND)."""
        if net is None:
            return []
        return self.caps_between(net, self.gnd if other is None else other)

    def cap_total(self, net, other=None):
        return sum(c for _, c in self.cap_list(net, other) if c)

    def non_cap_members(self, net, exclude=()):
        """Members of `net` other than capacitors to GND and the parts in `exclude`."""
        out = []
        for r, p in self.mems(net):
            if r in exclude:
                continue
            if self.kind[r] == "cap" and len(self.pins_of(r)) == 2 and self.other_end(r, p)[1] == self.gnd:
                continue
            out.append((r, p))
        return out

    def through_series(self, net, kinds=("ind",), max_ohm=None, depth=2, exclude=(), no_enter=()):
        """Nets reachable from `net` through 2-pin parts of `kinds` (resistors only if <= max_ohm), never
        entering the nets in `no_enter`: {net: [refs on the way]} including `net` itself."""
        seen = {net: []}
        frontier = [net]
        for _ in range(depth):
            nxt = []
            for n in frontier:
                for ref, pin, onet in self.two_pin_parts_on(n, kinds):
                    if ref in exclude or onet is None or onet in seen or onet in no_enter:
                        continue
                    if self.kind[ref] == "res" and max_ohm is not None:
                        v = parse_number(self.value(ref), "R")
                        if v is None or v > max_ohm:
                            continue
                    seen[onet] = seen[n] + [ref]
                    nxt.append(onet)
            frontier = nxt
        return seen

    def resistance_to_rails(self, start, rails, skip_kinds=()):
        """DC resistance from `start` to the set of `rails` (all at 0 V) through resistors only
        (nodal analysis on the resistor network reachable from `start`).  Returns (ohms or None if no
        path, [resistor refs used])."""
        nodes, used, q = {start}, set(), [start]
        while q:
            n = q.pop()
            if n in rails:
                continue
            for ref, pin, onet in self.two_pin_parts_on(n, ("res",)):
                if onet is None or self.kind[ref] in skip_kinds:
                    continue
                if parse_number(self.value(ref), "R") is None:
                    continue
                used.add(ref)
                if onet not in nodes:
                    nodes.add(onet)
                    q.append(onet)
        if not (nodes & set(rails)):
            return None, sorted(used)
        inner = sorted(n for n in nodes if n not in rails and n != start)
        idx = {n: i for i, n in enumerate(inner)}
        size = len(inner)
        a = [[0.0] * (size + 1) for _ in range(size)]   # G * v = b, start held at 1 V, rails at 0 V
        for ref in used:
            p1, p2 = self.pins_of(ref)
            n1, n2 = self.net(ref, p1), self.net(ref, p2)
            g = 1.0 / parse_number(self.value(ref), "R")
            for x, y in ((n1, n2), (n2, n1)):
                if x in idx:
                    a[idx[x]][idx[x]] += g
                    if y in idx:
                        a[idx[x]][idx[y]] -= g
                    elif y == start:
                        a[idx[x]][size] += g * 1.0
        for i in range(size):                            # Gaussian elimination
            piv = max(range(i, size), key=lambda r: abs(a[r][i]))
            a[i], a[piv] = a[piv], a[i]
            if abs(a[i][i]) < 1e-30:
                continue
            for r in range(size):
                if r != i and a[r][i]:
                    f = a[r][i] / a[i][i]
                    a[r] = [x - f * y for x, y in zip(a[r], a[i])]
        v = {n: (a[idx[n]][size] / a[idx[n]][idx[n]] if abs(a[idx[n]][idx[n]]) > 1e-30 else 0.0) for n in inner}
        v[start] = 1.0
        current = 0.0
        for ref in used:
            p1, p2 = self.pins_of(ref)
            n1, n2 = self.net(ref, p1), self.net(ref, p2)
            g = 1.0 / parse_number(self.value(ref), "R")
            if n1 == start and n2 != start:
                current += g * (1.0 - v.get(n2, 0.0))
            elif n2 == start and n1 != start:
                current += g * (1.0 - v.get(n1, 0.0))
        return (1.0 / current if current > 0 else None), sorted(used)

    def net_voltage(self, net, vbus):
        """DC voltage of a power net, or of a net behind a bead, with `vbus` on the USB connector; None for a signal."""
        if net == self.gnd and net is not None:
            return 0.0
        rail, _ = self.supply_of(net)
        return {self.vbus: vbus, self.vaud: vbus, self.vdd: V_VDD}.get(rail) if rail else None

    def net_voltage_max(self, net):
        return self.net_voltage(net, V_VBUS_MAX)

    def net_voltage_nom(self, net):
        return self.net_voltage(net, V_VBUS_NOM)


# ----------------------------------------------------------------------------
# Report
# ----------------------------------------------------------------------------
class Report:
    def __init__(self):
        self.items = []

    def add(self, code, name, status, source_key, details=None):
        src = SRC.get(source_key, source_key)
        self.items.append((code, name, status, src, list(details or [])))

    def print(self, title):
        print("=" * 100)
        print("check_circuit.py - %s" % title)
        print("=" * 100)
        for code, name, status, src, details in self.items:
            print("[%s] %s  %s" % (status, code, name))
            print("       source: %s" % src)
            for d in details:
                print("       - %s" % d)
        counts = {s: sum(1 for i in self.items if i[2] == s) for s in (PASS, FAIL, WARN, SKIP)}
        print("-" * 100)
        print("SUMMARY: %d PASS, %d FAIL, %d WARN, %d SKIP" % (counts[PASS], counts[FAIL], counts[WARN], counts[SKIP]))
        for s in (FAIL, WARN):
            lst = [i for i in self.items if i[2] == s]
            if lst:
                print("%s:" % s)
                for code, name, status, src, details in lst:
                    print("  %s %s" % (code, name))
        print()
        return counts[FAIL] == 0


# -------------------------------------------------------- the netlist itself
def check_consistency(nl, rep):
    """N00: parts[].pins[].net and nets{} describe the same connectivity."""
    bad = []
    seen = set()
    for net, conns in nl.nets.items():
        for ref, pin in conns:
            seen.add((ref, str(pin)))
            if ref not in nl.parts:
                bad.append("net %s lists unknown part %s" % (net, ref))
            elif nl.net(ref, pin) != net:
                bad.append("net %s lists %s.%s but that pin says net %s" % (net, ref, pin, nl.net(ref, pin)))
    for ref, p in nl.parts.items():
        for pin, pd in p["pins"].items():
            if pd.get("net") is not None and (ref, str(pin)) not in seen:
                bad.append("%s.%s says net %s but the net does not list it" % (ref, pin, pd["net"]))
            if pd.get("net") is not None and pd["net"] not in nl.nets:
                bad.append("%s.%s refers to undefined net %s" % (ref, pin, pd["net"]))
    rep.add("N00", "netlist self-consistency (parts vs nets tables)", FAIL if bad else PASS, "NETLIST",
            bad[:20] or ["%d parts, %d nets" % (len(nl.parts), len(nl.nets))])


def pin_may_float(nl, ref, pin):
    """True if the datasheet lets the pin stay open, False if it must be connected."""
    k = nl.kind[ref]
    pin = str(pin)
    if k == "hub":
        nm = CH334P_PINS.get(pin)                       # None: the exposed pad, the CH334P's only GND (p.2)
        # unused ports; p.4 'leave floating'; internal pull-up (p.5)
        return nm is not None and (bool(re.fullmatch(r"D[PM][1-4]", nm)) or nm in ("RESET#/CDP", "PGANG"))
    if k == "codec":
        return HS100B_PINS.get(pin) in HS100B_OPEN_OK
    if k == "hpamp":
        return PAM8908_PINS.get(pin) is None            # only the exposed pad may float (p.9)
    if k == "loadsw":
        return TPS22919_PINS.get(pin) in ("NC", "QOD")  # p.3
    if k == "jack":
        return False
    if k == "rp2040":
        # supplies, the ground pad and TESTEN must be connected (Tables 619 / 621); GPIO have pull-downs at reset
        # (Table 615); XIN/XOUT, QSPI, USB, RUN and SWD are judged by Q06-Q11
        if not pin.isdigit() or int(pin) not in RP_PINS:
            return False
        return not (int(pin) in RP_SUPPLY_PINS - {RP_VREG_VOUT} or int(pin) == RP_TESTEN)
    if k == "ldo":
        return AP2112_ROLE.get(pin) == "NC"
    if k == "usbc":
        return USBC_ROLE.get(pin) == "SBU"
    if k == "tact":
        return True                                     # judged by R01
    return False


def check_floating(nl, rep):
    status = PASS
    d = []
    notes = defaultdict(list)
    for net, mems in nl.members.items():
        if len(mems) != 1:
            continue
        ref, pin = mems[0]
        if nl.kind[ref] == "jumper":
            continue
        status = FAIL
        d.append("net %s has only %s.%s (%s) - FLOATING" % (net, ref, pin, nl.kind[ref]))
    for ref, p in nl.parts.items():
        for pin, pd in p["pins"].items():
            if pd.get("net") is not None or nl.dnp(ref):
                continue
            if pin_may_float(nl, ref, pin):
                notes[ref].append("%s %s" % (pin, pd.get("name") or ""))
            else:
                status = FAIL
                d.append("%s.%s (%s %s) unconnected - must be connected" % (ref, pin, nl.kind[ref], pd.get("name")))
    # a two-pin part with both pins on the same net is shorted out (wrong netlist or useless part)
    for ref in nl.parts:
        pins = nl.pins_of(ref)
        if len(pins) == 2 and nl.net(ref, pins[0]) is not None and nl.net(ref, pins[0]) == nl.net(ref, pins[1]):
            status = FAIL
            d.append("%s has both pins on net %s - component shorted out" % (nl.desc(ref), nl.net(ref, pins[0])))
    d += ["%s, open and allowed to be: %s" % (nl.desc(ref), ", ".join(v)) for ref, v in notes.items()]
    rep.add("N01", "no floating pin, no net with a single pin, no self-shorted part", status, "NETLIST", d)


# -------------------------------------------- RP2040 and its minimum circuit
def rp_chip(nl, rep, code, title, src):
    """The RP2040 ref, or None after adding a SKIP line for `code`."""
    if nl.rp:
        return nl.rp
    rep.add(code, title, SKIP, src, ["no RP2040 in this netlist"])
    return None


def rp_label(pin):
    return "%s (%d)" % (RP_PINS[int(pin)], int(pin))


def rp_rail(nl, net):
    """(nominal, min, max, ldo) of a rail made by a recognised AP2112K-3.3 (C51118.pdf p.8: +-1.5 %), else None."""
    for ldo in nl.refs("ldo"):
        if net is not None and not nl.dnp(ldo) and nl.net(ldo, "5") == net and "3.3" in nl.value(ldo):
            return (V_VDD, V_VDD * 0.985, V_VDD * 1.015, ldo)
    return None


def parallel(*rs):
    rs = [r for r in rs if r]
    return 1.0 / sum(1.0 / r for r in rs) if rs else None


def rp_boot_paths(nl):
    """[(resistor, ohms, strap net)] from QSPI_SS through one resistor to a net that is not a power rail."""
    ss = nl.rppin(RP_QSPI["QSPI_SS"])
    if ss is None:
        return []
    return [(ref, parse_number(nl.value(ref), "R"), onet) for ref, pin, onet in nl.two_pin_parts_on(ss, ("res",))
            if onet is not None and onet not in nl.power_nets()]


def button_to_gnd(nl, t, net):
    """True if tact switch t has its used pads on exactly `net` and GND."""
    used = {nl.net(t, p) for p in nl.pins_of(t)} - {None}
    return used == {net, nl.gnd}


def check_rp_pins(nl, rep):
    title = "RP2040 symbol pad numbers / names agree with the datasheet QFN-56 table (57 = the ground pad)"
    rp = rp_chip(nl, rep, "Q01", title, "RP_pins")
    if not rp:
        return
    status = PASS
    p = nl.parts[rp]
    d = ["%s: footprint %s, LCSC %s" % (nl.desc(rp), p.get("footprint") or "?", p.get("lcsc") or "?")]
    pins = p["pins"]
    missing = [q for q in RP_PINS if str(q) not in pins]
    extra = [q for q in pins if not (q.isdigit() and int(q) in RP_PINS)]
    if missing:
        status = FAIL
        d.append("symbol lacks pads %s" % missing)
    for q in extra:
        if nl.net(rp, q) not in (nl.gnd, None):
            status = FAIL
            d.append("pad %s is not in the datasheet table and sits on %s" % (q, nl.label(nl.net(rp, q))))
        else:
            d.append("extra pad %s (thermal / paste pad) on %s" % (q, nl.label(nl.net(rp, q))))
    named = 0
    for q, want in RP_PINS.items():
        got = nl.pin_name(rp, q)
        if not got or got == "~":
            continue
        named += 1
        ok = {rp_norm(want), rp_norm(want.split("/")[0])} | {rp_norm(a) for a in RP_ALIASES.get(want, ())}
        if rp_norm(got) not in ok:
            status = FAIL
            d.append("pad %d is named '%s' in the netlist but the datasheet has %s" % (q, got, want))
    d.append("%d of 57 pads carry a name%s" % (named, "; all agree with Tables 615-621" if status == PASS else ""))
    fp = (p.get("footprint") or "").upper()
    if "QFN-56" in fp and "EP3.2X3.2" not in fp:
        status = WARN if status == PASS else status
        d.append("footprint ePad is not 3.2 x 3.2 mm: the RP2040's pad is smaller than usual (5.1 p.607, Fig.167 p.608)")
    elif "QFN-56" in fp:
        d.append("footprint ePad 3.2 x 3.2 mm = the recommended footprint (Fig.167 p.608)")
    rep.add("Q01", title, status, "RP_pins", d)


def check_rp_gnd(nl, rep):
    title = "RP2040 ground pad (57, the only ground connection) on GND, TESTEN (19) tied to GND"
    rp = rp_chip(nl, rep, "Q02", title, "RP_pins")
    if not rp:
        return
    status = PASS
    g, t = nl.rppin(RP_GND), nl.rppin(RP_TESTEN)
    d = ["GND pad (57) -> %s ; TESTEN (19) -> %s" % (nl.label(g), nl.label(t))]
    if g is None or g != nl.gnd:
        status = FAIL
        d.append("the central pad is the RP2040's single ground connection (1.4.2, Table 621): it must be on GND")
    else:
        d.append("ground pad on GND; it carries all of the chip's ground current (solder paste and vias under it)")
    if t != nl.gnd:
        status = FAIL
        d.append("TESTEN must be tied to GND (1.4.2 'Tie to GND', Table 619 'connect to Gnd'): %s"
                 % ("left open, only the internal pull-down holds it" if t is None else "it is on %s" % nl.label(t)))
    else:
        d.append("TESTEN on GND as required (factory test mode off)")
    rep.add("Q02", title, status, "RP_pins", d)


def check_rp_supply(nl, rep):
    title = ("RP2040 supplies: IOVDD x6, VREG_VIN, USB_VDD, ADC_AVDD on the 3.3 V rail (single 3.3 V scheme), each "
             "inside its Table 634 range")
    rp = rp_chip(nl, rep, "Q03", title, "RP_power")
    if not rp:
        return
    status = PASS
    d = []
    rail = nl.vdd
    io = {q: nl.rppin(q) for q in RP_IOVDD}
    d.append("IOVDD pins %s -> %s" % (list(RP_IOVDD), sorted({nl.label(n) for n in io.values()}, key=str)))
    if None in io.values() or len(set(io.values())) != 1:
        status = FAIL
        d.append("all six IOVDD pins must be on one supply net (Table 621)")
    if rail is None or rail == nl.gnd or rail in (nl.vbus, nl.vaud):
        rep.add("Q03", title, FAIL, "RP_power", d + ["IOVDD on %s: 1.62-3.63 V required, abs max 3.63 V (Tables 622, "
                                                     "634)" % nl.label(rail)])
        return
    rv = rp_rail(nl, rail)
    if rv is None:
        status = WARN if status == PASS else status
        d.append("rail %s is not the output of a recognised AP2112K-3.3: voltage not verified" % nl.label(rail))
    else:
        d.append("rail %s from %s: 3.3 V +-1.5 %% = %.3f-%.3f V (C51118.pdf p.8)" % (nl.label(rail), nl.desc(rv[3]),
                                                                                   rv[1], rv[2]))
    for name, pin in (("IOVDD", RP_IOVDD[0]), ("VREG_VIN", RP_VREG_VIN), ("USB_VDD", RP_USB_VDD),
                      ("ADC_AVDD", RP_ADC_AVDD)):
        net = nl.rppin(pin)
        lo, hi = RP_RANGE[name]
        if net is None:
            status = FAIL
            d.append("%s (%d) unconnected%s" % (name, pin, {
                "USB_VDD": ": 'USB_VDD should not be left unconnected' (2.9.4)",
                "VREG_VIN": ": it also powers the power-on reset and brown-out detector (2.9.3)"}.get(name, "")))
            continue
        how = "on the rail"
        if net != rail:
            via = nl.through_series(net, kinds=("res", "ind"), max_ohm=1000, depth=1)
            if rail in via:
                how = "fed from the rail through %s (filter, as the Pico's ADC_AVDD)" % via[rail]
            else:
                status = WARN if status == PASS else status
                d.append("%s (%d) on %s, not the 3.3 V rail: level not verified" % (name, pin, nl.label(net)))
                continue
        if rv:
            ok = rv[1] >= lo and rv[2] <= hi
            d.append("%s (%d) %s: %.2f-%.2f V inside %g-%g V (Table 634)%s" % (
                name, pin, how, rv[1], rv[2], lo, hi, "" if ok else " - OUTSIDE"))
            if not ok:
                status = FAIL
            if name == "ADC_AVDD" and rv[1] < RP_ADC_GOOD:
                status = WARN if status == PASS else status
                d.append("ADC_AVDD below 2.97 V: ADC performance compromised (2.9.5)")
        else:
            d.append("%s (%d) %s" % (name, pin, how))
    if rv:
        d.append("IOVDD max %.3f V < abs max 3.63 V (Table 622); USB_VDD >= 3.135 V for the USB PHY; ADC_AVDD >= 2.97 V "
                 "for full ADC performance (2.9.5); one 3.3 V source for all four = the scheme of 2.9.7.1 / Fig.16, any "
                 "power-up order is allowed (2.9.6)" % rv[2])
    rep.add("Q03", title, status, "RP_power", d)


def check_rp_decoupling(nl, rep):
    title = "RP2040 decoupling: 100 nF per IOVDD / USB_VDD / ADC_AVDD / DVDD pin, 1 uF at VREG_VIN and at VREG_VOUT"
    rp = rp_chip(nl, rep, "Q04", title, "RP_decoup")
    if not rp:
        return
    status = PASS
    d = []

    def small(c):
        return c is not None and 47e-9 <= c <= 470e-9

    groups = defaultdict(list)
    for q in list(RP_IOVDD) + [RP_USB_VDD, RP_ADC_AVDD] + list(RP_DVDD):
        n = nl.rppin(q)
        if n is not None:
            groups[n].append(q)
    for net, pins in groups.items():
        caps = nl.cap_list(net)
        n100 = [(r, c) for r, c in caps if small(c)]
        flashes = [f for f in nl.fitted("flash") if nl.net(f, "8") == net]
        need = len(pins) + len(flashes)
        d.append("%s: %d RP2040 supply pin(s) %s%s; 100 nF-class capacitors %d %s" % (
            nl.label(net), len(pins), pins, " + the flash VCC (%s, design guide C5)" % flashes if flashes else "",
            len(n100), [r for r, _ in n100]))
        if not caps:
            status = FAIL
            d.append("no capacitor at all on %s" % nl.label(net))
        elif len(n100) < need:
            status = WARN if status == PASS else status
            d.append("fewer than one 100 nF per pin (2.9.1-2.9.5); the minimal design shares one between pins 48 and 49 "
                     "as a layout compromise (design guide 2.1.2 p.8)")
    for name, q in (("VREG_VIN", RP_VREG_VIN), ("VREG_VOUT", RP_VREG_VOUT)):
        net = nl.rppin(q)
        if net is None:
            d.append("%s (%d) open (judged in Q03 / Q05)" % (name, q))
            continue
        big = [(r, c) for r, c in nl.cap_list(net) if c and c >= 0.9e-6]
        if not big:
            status = FAIL
            d.append("%s (%d) on %s: no >= 1 uF capacitor - 'the regulator must have 1 uF capacitors placed close to its "
                     "input (VREG_VIN) and output (VREG_VOUT)' (2.10.1)" % (name, q, nl.label(net)))
        else:
            d.append("%s (%d) on %s: >= 1 uF present %s (2.10.1; the Pico uses 2.2 uF)" % (
                name, q, nl.label(net), [(r, fmt_c(c)) for r, c in big]))
    d.append("the netlist cannot show placement: each 100 nF next to its pin, the 1 uF parts next to pins 44 and 45 (small "
             "ceramics meet the regulator's ESR limits, design guide 2.1.3)")
    rep.add("Q04", title, status, "RP_decoup", d)


def check_rp_core(nl, rep):
    title = "RP2040 core supply: VREG_VOUT (45) feeds both DVDD pins (23, 50) on a net of their own (1.1 V, <= 100 mA)"
    rp = rp_chip(nl, rep, "Q05", title, "RP_vreg")
    if not rp:
        return
    status = PASS
    vout = nl.rppin(RP_VREG_VOUT)
    dv = [nl.rppin(q) for q in RP_DVDD]
    d = ["VREG_VOUT (45) -> %s ; DVDD (23) -> %s ; DVDD (50) -> %s" % (nl.label(vout), nl.label(dv[0]),
                                                                       nl.label(dv[1]))]
    rails = {n for n in (nl.vdd, nl.vbus, nl.vaud) if n}
    if any(n in rails for n in dv) or vout in rails:
        status = FAIL
        d.append("DVDD / VREG_VOUT on a supply rail: the core takes 1.05-1.16 V (Table 634)")
    elif None in dv or dv[0] != dv[1] or dv[0] == nl.gnd:
        status = FAIL
        d.append("both DVDD pins must be on one 1.1 V core net (Table 621, 2.9.2)")
    elif vout == dv[0]:
        others = [(r, q) for r, q in nl.non_cap_members(vout, exclude=(rp,)) if nl.kind[r] != "tp"]
        if others:
            status = WARN
            d.append("the 1.1 V net also feeds %s: the regulator gives 100 mA in all (2.10), meant for the core" % others)
        else:
            d.append("VREG_VOUT -> DVDD 23 + 50, nothing but capacitors on the net: the single 3.3 V scheme (2.9.7.1, "
                     "Fig.16); the regulator starts at 1.1 V (2.10), inside 1.05-1.16 V (Table 634), and its only load "
                     "is the core (100 mA max)")
    elif vout is None:
        status = WARN
        d.append("external core supply (VREG_VOUT open, 2.9.7.2): DVDD on %s - its 1.05-1.16 V not verified here"
                 % nl.label(dv[0]))
    else:
        status = FAIL
        d.append("VREG_VOUT on %s but DVDD on %s: the core is not fed by the regulator" % (nl.label(vout),
                                                                                          nl.label(dv[0])))
    rep.add("Q05", title, status, "RP_vreg", d)


def check_rp_crystal(nl, rep):
    title = ("RP2040 12 MHz crystal on XIN / XOUT: load capacitors from CL and stray, damping resistor on XOUT, ESR and "
             "drive level (Hardware design with RP2040 2.3)")
    rp = rp_chip(nl, rep, "Q06", title, "RP_xosc")
    if not rp:
        return
    status = PASS
    xin, xout = nl.rppin(RP_XIN), nl.rppin(RP_XOUT)
    d = ["XIN (20) -> %s ; XOUT (21) -> %s" % (nl.label(xin), nl.label(xout))]
    if xin is None:
        rep.add("Q06", title, FAIL, "RP_xosc", d + ["nothing on XIN: the USB boot ROM needs a 12 MHz crystal or clock "
                                                   "(1.4.2)"])
        return
    xts = [r for r in nl.fitted("xtal") if xin in {nl.net(r, q) for q in nl.pins_of(r)}]
    if not xts:
        st = WARN if xout is None else FAIL
        rep.add("Q06", title, st, "RP_xosc", d + [
            "no crystal on XIN: %s" % ("XIN as a single-ended 12 MHz CMOS clock input with XOUT open is allowed (1.4.2, "
                                       "Table 628 levels) - the clock source is not verified here" if xout is None
                                       else "XOUT is connected but there is no crystal between XIN and XOUT")])
        return
    y = xts[0]
    ynets = {q: nl.net(y, q) for q in nl.pins_of(y)}
    sig = sorted(q for q, n in ynets.items() if n not in (nl.gnd, None))
    xo2 = [ynets[q] for q in sig if ynets[q] != xin]
    if len(sig) != 2 or len(xo2) != 1:
        rep.add("Q06", title, FAIL, "RP_xosc", d + ["%s pins %s: expected one pin on XIN and one on the XOUT side"
                                                   % (y, {q: nl.label(n) for q, n in ynets.items()})])
        return
    xo2 = xo2[0]
    rser = None
    if xo2 != xout:
        rs = nl.resistors_between(xout, xo2) if xout else []
        if len(rs) != 1:
            rep.add("Q06", title, FAIL, "RP_xosc", d + ["%s's second pin is on %s, neither XOUT nor one resistor away "
                                                       "from it" % (y, nl.label(xo2))])
            return
        rser = rs[0]
    lcsc = (nl.parts[y].get("lcsc") or "").upper()
    known = lcsc == "C20625731" or "ABM8-272" in nl.value(y).upper()
    f = re.search(r"(\d+(?:[.,]\d+)?)\s*MHZ", nl.value(y).upper())
    fmhz = float(f.group(1).replace(",", ".")) if f else (12.0 if known else None)
    d.append("%s between XIN and %s%s" % (nl.desc(y), nl.label(xo2), " (behind %s %s from XOUT)" % (
        rser[0], fmt_r(rser[1])) if rser else ""))
    if fmhz is None or abs(fmhz - 12.0) > 1e-3:
        status = FAIL
        d.append("crystal value '%s': the USB boot ROM needs 12 MHz (1.4.2; 1-15 MHz otherwise, 2.16.1)" % nl.value(y))
    if known:
        x = XTAL_ABM8
        d.append("Abracon ABM8-272-T3 (LCSC %s): the crystal recommended in 2.16.1.1 and used on the Pico - CL 10 pF, "
                 "ESR <= 50 Ohm, C0 <= 3 pF, drive <= 200 uW" % (lcsc or "?"))
        if sig != ["1", "3"]:
            status = FAIL
            d.append("crystal on pads %s: the ABM8-272-T3 has it between pads 1 and 3, pads 2 and 4 are GND (page 4 of 9)"
                     % sig)
    else:
        x = None
        status = WARN if status == PASS else status
        d.append("crystal '%s' (LCSC %s) is not the ABM8-272-T3: 2.16.1.1 asks to test any other crystal over "
                 "temperature; CL assumed 10 pF" % (nl.value(y), lcsc or "?"))
    cl = XTAL_ABM8["CL"]
    for q, n in ynets.items():
        if q not in sig and n not in (nl.gnd, None):
            status = FAIL
            d.append("%s pad %s (case) on %s - case pads go to GND or stay open" % (y, q, nl.label(n)))
    # nothing else on the oscillator nets
    allowed = {rp, y} | ({rser[0]} if rser else set())
    for net, nm in ((xin, "XIN"), (xo2, "XOUT side"), (xout, "XOUT")):
        if net is None:
            continue
        extra = [(r, q) for r, q in nl.mems(net) if r not in allowed and nl.kind[r] != "cap"]
        if extra:
            status = FAIL
            d.append("%s net also connects %s - oscillator nets carry only the crystal, its capacitors and the damping "
                     "resistor" % (nm, extra))
    if rser and nl.cap_list(xout):
        status = WARN if status == PASS else status
        d.append("capacitor on XOUT itself (before the damping resistor): not in the reference circuit")
    c_in, c_out = nl.cap_list(xin), nl.cap_list(xo2)
    if len(c_in) != 1 or len(c_out) != 1 or c_in[0][1] is None or c_out[0][1] is None:
        status = FAIL
        d.append("expected one load capacitor from each crystal pin to GND, found XIN %s / XOUT side %s" % (c_in, c_out))
    else:
        c1, c2 = c_in[0][1], c_out[0][1]
        cser = c1 * c2 / (c1 + c2)
        cl_eff = cser + RP_STRAY
        d.append("load: %s %s and %s %s in series = %s + %s stray (PCB + XIN/XOUT, design guide 2.3) = %s for CL %s; "
                 "C = 2 x (CL - stray) = %s" % (c_in[0][0], fmt_c(c1), c_out[0][0], fmt_c(c2), fmt_c(cser),
                                                fmt_c(RP_STRAY), fmt_c(round(cl_eff * 1e13) / 1e13), fmt_c(cl),
                                                fmt_c(2 * (cl - RP_STRAY))))
        if abs(c1 - c2) > 0.05 * max(c1, c2):
            status = WARN if status == PASS else status
            d.append("the two load capacitors differ: the design guide uses two of equal value")
        dev = cl_eff - cl
        if abs(dev) <= 1e-12 + 1e-15:
            d.append("%+.1f pF from CL: the design guide's own 10.5 pF for 10 pF is 'close enough' (2.3 p.9)" % (dev * 1e12))
        elif abs(dev) <= 2e-12:
            status = WARN if status == PASS else status
            d.append("%+.1f pF from CL: pulls the frequency and changes the oscillator margin - not the tuned circuit "
                     "(2.16.1.1: test over temperature)" % (dev * 1e12))
        else:
            status = FAIL
            d.append("%+.1f pF from CL: the crystal is not loaded as specified" % (dev * 1e12))
    if rser is None:
        status = WARN if status == PASS else status
        d.append("no damping resistor between XOUT and the crystal: the design guide's 1 kOhm (R5) with the 50 Ohm ESR "
                 "crystal keeps it from being over-driven at 3.3 V (2.3 p.10; Pico R14)")
    elif rser[1] is None or abs(rser[1] - 1e3) > 0.05e3:
        status = WARN if status == PASS else status
        d.append("damping resistor %s %s: the ABM8-272-T3 circuit is tuned for 1 kOhm at 3.3 V (2.16.1.1; design guide "
                 "2.3: any deviation needs extensive testing)" % (rser[0], fmt_r(rser[1])))
    else:
        d.append("damping resistor %s 1 kOhm on XOUT, as R5 in the minimal design and R14 on the Pico" % rser[0])
    if x:
        vpp = V_VDD * 1.015
        dl = x["ESR"] * (math.pi * x["f"] * (x["C0"] + x["CL"]) * vpp) ** 2 / 2
        d.append("drive level, upper bound with the full IOVDD swing across the crystal: ESR x (pi f (C0 + CL) Vpp)^2 / 2 "
                 "= %.0f uW <= %.0f uW max (the 1 kOhm keeps the real swing lower)" % (dl * 1e6, x["drive_max"] * 1e6))
        if dl > x["drive_max"]:
            status = WARN if status == PASS else status
        d.append("frequency error <= +-%d ppm (tolerance + stability + 1st-year aging, page 2 of 9): inside the 1000 ppm "
                 "the RP2040 clocks are designed for (2.15 p.181)" % x["ppm"])
    d.append("layout: crystal and capacitors close to pins 20/21, short tracks (stray capacitance is part of the load)")
    rep.add("Q06", title, status, "RP_xosc", d)


def check_rp_flash(nl, rep):
    title = ("QSPI flash: each RP2040 QSPI pin on its W25Q128JV pin (/CS, CLK, IO0-IO3), VCC on the 3.3 V rail with "
             "decoupling, nothing else on the bus")
    rp = rp_chip(nl, rep, "Q07", title, "RP_flash")
    if not rp:
        return
    q = {nm: nl.rppin(p) for nm, p in RP_QSPI.items()}
    fls = nl.fitted("flash")
    if not fls:
        rep.add("Q07", title, FAIL, "RP_flash", ["no QSPI flash: the RP2040 has no program memory of its own and boots "
                                                 "from external flash (2.8.1; design guide 2.2)"])
        return
    status = PASS
    f = fls[0]
    d = ["%s, LCSC %s" % (nl.desc(f), nl.parts[f].get("lcsc") or "?")]
    vu = nl.value(f).upper()
    if not ((nl.parts[f].get("lcsc") or "").upper() == "C97521" or "W25Q" in vu):
        status = WARN
        d.append("not a W25Q: pinout taken from the W25Q128JV (the usual 8-pin QSPI pinout) - check its own datasheet")
    for p, want in W25_PINS.items():
        got = nl.pin_name(f, p)
        if got and got != "~":
            ok = {rp_norm(want)} | {rp_norm(a) for a in W25_ALIASES.get(want, ())}
            if rp_norm(got) not in ok:
                status = FAIL
                d.append("flash pin %s named '%s', the W25Q128JV has %s (p.5)" % (p, got, want))
    for p, want in W25_PINS.items():
        net = nl.net(f, p)
        if want == "GND":
            if net != nl.gnd:
                status = FAIL
                d.append("pin 4 GND on %s" % nl.label(net))
        elif want == "VCC":
            rv = rp_rail(nl, net)
            if net is None or net != nl.vdd:
                status = FAIL
                d.append("pin 8 VCC on %s: it must share the RP2040's 3.3 V rail (QSPI levels = IOVDD)" % nl.label(net))
            elif rv is None:
                status = WARN if status == PASS else status
                d.append("VCC rail voltage not verified")
            else:
                d.append("VCC on %s: %.2f-%.2f V inside 3.0-3.6 V (133 MHz) / 2.7-3.6 V (9.2 p.60), abs max 4.6 V"
                         % (nl.label(net), rv[1], rv[2]))
            caps = [(r, c) for r, c in nl.cap_list(net) if c and c <= 470e-9]
            if not caps:
                status = WARN if status == PASS else status
                d.append("no 100 nF-class capacitor on the flash VCC rail (design guide C5)")
        else:
            qn = W25_QSPI[p]
            if net is None or net != q[qn]:
                status = FAIL
                d.append("flash pin %s %s on %s, expected the RP2040 %s (pad %d) net %s" % (
                    p, want, nl.label(net), qn, RP_QSPI[qn], nl.label(q[qn])))
            else:
                d.append("%s (%d) -> flash %s %s" % (qn, RP_QSPI[qn], p, want))
    for qn, net in q.items():
        if net is None:
            continue
        extra = [(r, p) for r, p in nl.mems(net) if r not in (rp, f) and nl.kind[r] != "tp"]
        if qn == "QSPI_SS":
            extra = [(r, p) for r, p in extra if nl.kind[r] != "res"]       # pull-up and BOOT resistor: Q08
        if extra:
            status = FAIL
            d.append("%s also carries %s: the QSPI pins are wired straight to the flash (design guide 2.2)" % (qn, extra))
    m = re.search(r"W25Q(\d+)", vu)
    if m:
        mb = int(m.group(1)) / 8.0
        if mb > 16:
            status = WARN if status == PASS else status
            d.append("%g MB part: the RP2040 supports up to 16 MB (design guide 2.2)" % mb)
        else:
            d.append("%g MB (%s Mbit) <= the 16 MB the RP2040 supports (design guide 2.2); the W25Q answers 03h / 02h / "
                     "05h / 06h / 20h and the boot ROM's XIP exit sequence (design guide 2.6)" % (mb, m.group(1)))
    d.append("layout: short direct QSPI tracks next to the RP2040 (design guide 2.2), 100 nF next to pin 8")
    rep.add("Q07", title, status, "RP_flash", d)


def check_rp_bootsel(nl, rep):
    title = ("RP2040 BOOTSEL strap: QSPI_SS pulled up to the flash VCC (or by the chip alone); BOOT to GND through a "
             "resistor that reads low at boot yet lets QSPI_SS over-drive it")
    rp = rp_chip(nl, rep, "Q08", title, "RP_boot")
    if not rp:
        return
    ss = nl.rppin(RP_QSPI["QSPI_SS"])
    if ss is None:
        rep.add("Q08", title, FAIL, "RP_boot", ["QSPI_SS (56) unconnected: no flash chip select"])
        return
    status = PASS
    d = ["QSPI_SS (56) -> %s" % nl.label(ss)]
    rv = rp_rail(nl, nl.vdd)
    vmax = rv[2] if rv else V_VDD * 1.015
    fls = nl.fitted("flash")
    fvcc = nl.net(fls[0], "8") if fls else None
    ups = [(r, parse_number(nl.value(r), "R"), o) for r, p, o in nl.two_pin_parts_on(ss, ("res",))
           if o in nl.power_nets() and o != nl.gnd]
    downs = [(r, parse_number(nl.value(r), "R")) for r, p, o in nl.two_pin_parts_on(ss, ("res",)) if o == nl.gnd]
    direct = [r for r, p in nl.mems(ss) if nl.kind[r] in ("tact", "jumper")]
    if direct:
        status = FAIL
        d.append("%s straight on QSPI_SS: pressed while the chip drives QSPI_SS high, the pin is shorted to GND - the "
                 "design guide puts 1 kOhm in series (2.2)" % direct)
    for r, v, o in ups:
        if fvcc and o != fvcc:
            status = FAIL
            d.append("pull-up %s to %s, but the flash VCC is %s: /CS must track the flash's VCC (W25Q 4.1)"
                     % (r, nl.label(o), nl.label(fvcc)))
        else:
            d.append("pull-up %s %s to %s (the flash VCC): /CS follows VCC from the first moment of power-up (W25Q 4.1, "
                     "6.5); the minimal design has this 10k as an option (design guide 2.2)" % (r, fmt_r(v), nl.label(o)))
    if not ups:
        d.append("no external pull-up: only the RP2040's own (Table 616), not guaranteed in the first moments of power-up; "
                 "the minimal design and the Pico leave it unfitted with the W25Q (design guide 2.2)")
    if downs:
        status = FAIL
        d.append("resistor %s from QSPI_SS to GND: the boot ROM would see 'CS tied low' at every reset (2.8.1)" % downs)
    rpu = parallel(*([v for _, v, _ in ups] + [RP_RPU[0]]))
    found = False
    for ref, rb, net in rp_boot_paths(nl):
        mem = [(r, p) for r, p in nl.mems(net) if r != ref]
        btns = [r for r, p in mem if nl.kind[r] == "tact"]
        jmps = [r for r, p in mem if nl.kind[r] == "jumper"]
        tps = [r for r, p in mem if nl.kind[r] in ("tp", "conn")]
        other = [(r, p) for r, p in mem if r not in btns + jmps + tps]
        if other or not (btns or jmps or tps):
            status = WARN if status == PASS else status
            d.append("%s %s from QSPI_SS to %s, which carries %s: not a BOOT strap" % (ref, fmt_r(rb), nl.label(net), mem))
            continue
        found = True
        for b in btns:
            if not button_to_gnd(nl, b, net):
                status = FAIL
                d.append("%s on %s does not close to GND" % (b, nl.label(net)))
        if rb is None:
            status = FAIL
            d.append("%s: value '%s' not readable" % (ref, nl.value(ref)))
            continue
        v_low = vmax * rb / (rb + rpu)
        d.append("BOOT %s: QSPI_SS -> %s %s -> %s -> GND; pressed: %.2f V x %s / (%s + %s) = %.2f V (pull-ups %s || "
                 "internal >= %s) <= VIL 0.8 V (Table 625): the boot ROM sees CS tied low and enters USB boot (2.8.1)" % (
                     btns + jmps + tps, ref, fmt_r(rb), nl.label(net), vmax, fmt_r(rb), fmt_r(rb), fmt_r(round(rpu)),
                     v_low, [fmt_r(v) for _, v, _ in ups] or "none", fmt_r(RP_RPU[0])))
        if v_low > RP_VIL:
            status = FAIL
            d.append("  %.2f V is above VIL 0.8 V: BOOTSEL would not be detected - lower %s or raise the pull-up"
                     % (v_low, ref))
        rb_min = RP_VOH_MIN / RP_DRIVE_DEFAULT
        i = RP_VOH_MIN / rb
        d.append("  held while QSPI_SS is driven high: %s takes %.1f mA at VOH 2.62 V, within the default 4 mA drive "
                 "(Tables 614 / 625), so /CS stays >= 2.62 V > the flash's VIH 0.7 VCC = %.2f V (W25Q 9.4): the "
                 "'over-drive' the design guide asks R1 for (2.2)" % (ref, i * 1e3, 0.7 * vmax))
        if rb < rb_min:
            status = FAIL
            d.append("  %s < %s: more than 4 mA, QSPI_SS cannot hold a valid high with the button pressed" % (
                fmt_r(rb), fmt_r(round(rb_min))))
        d.append("  while held the flash /CS sits at %.2f V (selected) but sees no clock: harmless, as on the Pico (R11 1K)"
                 % v_low)
    if not found:
        status = WARN if status == PASS else status
        d.append("no BOOT strap (button, jumper or test point through a resistor): the boot ROM falls back to USB only "
                 "when no valid image is found (2.8.1); a valid but broken image could then be left only via SWD")
    rep.add("Q08", title, status, "RP_boot", d)


def check_rp_run(nl, rep):
    title = ("RP2040 RUN (26): high to run (internal / external pull-up or IOVDD), only a reset button, capacitor or "
             "test point to GND")
    rp = rp_chip(nl, rep, "Q09", title, "RP_run")
    if not rp:
        return
    run = nl.rppin(RP_RUN)
    status = PASS
    d = ["RUN (26) -> %s" % nl.label(run)]
    if run is None:
        d.append("open: the internal pull-up (Table 619; ~50 kOhm on the Pico, 2.1) keeps the chip running - no hardware "
                 "reset")
    elif run == nl.gnd:
        status = FAIL
        d.append("RUN on GND: the chip is held in reset (2.7)")
    elif run == nl.vdd:
        d.append("tied to IOVDD: allowed when no external reset is needed (1.4.2)")
    elif run in nl.power_nets():
        status = FAIL
        d.append("RUN tied to %s: above IOVDD + 0.5 V (Table 622)" % nl.labels[run])
    else:
        up = False
        for r, p in nl.mems(run, exclude=rp):
            k = nl.kind[r]
            if k in ("tp", "conn"):
                d.append("%s: test point / header (an external reset or probe can pull RUN low)" % r)
            elif k == "tact":
                if button_to_gnd(nl, r, run):
                    d.append("%s: push button RUN -> GND = reset (pad pairing in R01)" % r)
                else:
                    status = FAIL
                    d.append("%s on RUN does not close to GND" % r)
            elif k == "res":
                _, o = nl.other_end(r, p)
                v = parse_number(nl.value(r), "R")
                if o == nl.vdd:
                    up = True
                    d.append("%s %s pull-up to IOVDD (on top of the internal one): %.2f mA while the button is held"
                             % (r, fmt_r(v), V_VDD / v * 1e3 if v else 0))
                else:
                    status = FAIL
                    d.append("%s from RUN to %s: RUN must idle high" % (r, nl.label(o)))
            elif k == "cap" and nl.other_end(r, p)[1] == nl.gnd:
                d.append("%s: capacitor to GND delays the release of reset (allowed)" % r)
            else:
                status = WARN if status == PASS else status
                d.append("%s (%s) on RUN: anything driving RUN must only pull it low (open drain)" % (r, k))
        if not up:
            d.append("no external pull-up: the internal one holds RUN high (Table 619)")
    d.append("RUN is a fault-tolerant input (Table 619): a reset line from a probe is safe even with the board off")
    rep.add("Q09", title, status, "RP_run", d)


def check_rp_swd(nl, rep):
    title = "RP2040 SWCLK (24) / SWDIO (25): test points or a header only (internal pull-ups), GND and 3.3 V for the probe"
    rp = rp_chip(nl, rep, "Q10", title, "RP_swd")
    if not rp:
        return
    status = PASS
    d = []
    reached = False
    for pin, nm in ((RP_SWCLK, "SWCLK"), (RP_SWDIO, "SWDIO")):
        net = nl.rppin(pin)
        if net is None:
            d.append("%s (%d) open: allowed (internal pull-up) - no debug access; code still loads over USB (2.8.1)"
                     % (nm, pin))
            continue
        others = nl.mems(net, exclude=rp)
        kinds = sorted({nl.kind[r] for r, _ in others})
        d.append("%s (%d) -> %s : %s" % (nm, pin, nl.label(net), others or "nothing else"))
        if net in nl.power_nets():
            status = FAIL
            d.append("%s shorted to %s" % (nm, nl.labels[net]))
        if any(k not in ("tp", "conn", "res") for k in kinds):
            status = FAIL
            d.append("%s is loaded by %s - only test points / a debug header (and a series R) belong there" % (nm, kinds))
        if others:
            reached = True
    d.append("internal pull-ups on both (Table 618; nominally 60 kOhm, Pico 4.8): no external resistors needed")
    if reached:
        tp_nets = {nl.net(r, p) for r in nl.refs("tp") for p in nl.pins_of(r)}
        for net, nm in ((nl.gnd, "GND"), (nl.vdd, "3.3 V")):
            if net not in tp_nets and not any(nl.kind[r] == "conn" for r, _ in nl.mems(net)):
                status = WARN if status == PASS else status
                d.append("no test point or header on %s for the probe" % nm)
    rep.add("Q10", title, status, "RP_swd", d)


def check_rp_usb(nl, rep):
    title = ("RP2040 USB_DP (47) / USB_DM (46): one 27 Ohm series resistor each to one USB port (hub DPn/DMn or the "
             "receptacle), not swapped, no external pull-up / pull-down")
    rp = rp_chip(nl, rep, "Q11", title, "RP_usb")
    if not rp:
        return
    dp, dn = nl.rppin(RP_USB_DP), nl.rppin(RP_USB_DM)
    d = ["USB_DP (47) -> %s ; USB_DM (46) -> %s" % (nl.label(dp), nl.label(dn))]
    if dp is None or dn is None or dp == dn:
        rep.add("Q11", title, FAIL, "RP_usb", d + ["USB_DP and USB_DM must be two connected, distinct nets"])
        return
    status = PASS
    far = {}
    for net, nm, role in ((dp, "USB_DP", "D+"), (dn, "USB_DM", "D-")):
        rs = nl.two_pin_parts_on(net, ("res",))
        rest = [(r, p) for r, p in nl.mems(net, exclude=rp) if r not in [x[0] for x in rs] and nl.kind[r] != "tp"]
        if rest:
            status = FAIL
            d.append("%s also carries %s: the bus pull-ups / pull-downs are inside (1.4.2), nothing else belongs here"
                     % (nm, rest))
        if len(rs) != 1:
            status = FAIL
            d.append("%s needs exactly one 27 Ohm series resistor ('required', 1.4.2 / Table 620), found %s"
                     % (nm, [r for r, _, _ in rs]))
            continue
        r, _, o = rs[0]
        v = parse_number(nl.value(r), "R")
        if v is None or not (24.3 <= v <= 29.7):
            status = FAIL
            d.append("%s: series resistor %s = %s, not 27 Ohm" % (nm, r, fmt_r(v)))
        else:
            d.append("%s -> %s %s Ohm -> %s" % (nm, r, fmt_r(v), nl.label(o)))
        far[role] = o
    if len(far) == 2:
        hubs = nl.fitted("hub")
        rdp, rdn = receptacle_data_nets(nl)
        if hubs:
            h = hubs[0]
            hp = [CH334P_PINS.get(p, "?") for r, p in nl.mems(far["D+"]) if r == h]
            hn = [CH334P_PINS.get(p, "?") for r, p in nl.mems(far["D-"]) if r == h]
            mp = re.fullmatch(r"D([PM])([1-4U])", hp[0]) if len(hp) == 1 else None
            mn = re.fullmatch(r"D([PM])([1-4U])", hn[0]) if len(hn) == 1 else None
            if not (mp and mn):
                status = FAIL
                d.append("the far side of the resistors meets hub pins %s / %s: expected one downstream DPn / DMn"
                         % (hp, hn))
            elif "U" in (mp.group(2), mn.group(2)) or mp.group(2) != mn.group(2):
                status = FAIL
                d.append("RP2040 on hub pins %s / %s: must be the two lines of one downstream port" % (hp[0], hn[0]))
            elif (mp.group(1), mn.group(1)) != ("P", "M"):
                status = FAIL
                d.append("SWAPPED: USB_DP reaches %s, USB_DM reaches %s" % (hp[0], hn[0]))
            else:
                d.append("hub %s port %s: DP%s = USB_DP, DM%s = USB_DM (full-speed device behind the hub, U03)"
                         % (h, mp.group(2), mp.group(2), mp.group(2)))
        elif rdp and rdn:
            if (far["D+"], far["D-"]) == (rdn, rdp):
                status = FAIL
                d.append("SWAPPED: USB_DP reaches the receptacle D-")
            elif (far["D+"], far["D-"]) != (rdp, rdn):
                status = FAIL
                d.append("the resistors do not reach the receptacle D+ / D- (%s / %s)" % (rdp, rdn))
            else:
                d.append("straight to the receptacle D+ / D- (as the Pico, 4.7)")
        else:
            status = WARN if status == PASS else status
            d.append("no hub and no receptacle: the USB port is not in this netlist")
    d.append("a VBUS-detect GPIO is optional: without one, firmware forces VBUS detect in USB_PWR (4.1.2.10 p.394)")
    d.append("layout: the 27 Ohm parts close to the RP2040, the pair routed as 90 Ohm differential over unbroken ground "
             "(design guide 2.4.1); USB_VDD 3.3 V checked in Q03")
    rep.add("Q11", title, status, "RP_usb", d)


def check_rp_budget(nl, rep):
    title = ("3.3 V rail budget: RP2040 + flash + resistive loads (datasheet maxima) vs the AP2112K-3.3 (600 mA) and its "
             "SOT25 dissipation")
    rp = rp_chip(nl, rep, "Q12", title, "RP_budget")
    if not rp:
        return
    rail = nl.vdd
    rv = rp_rail(nl, rail)
    if rv is None:
        rep.add("Q12", title, WARN, "RP_budget", ["3.3 V rail %s is not made by a recognised AP2112K-3.3: budget not "
                                                  "checked" % nl.label(rail)])
        return
    ldo = rv[3]
    status = PASS
    items = [("RP2040 core regulator, rated maximum (2.10)", RP_VREG_IMAX),
             ("RP2040 IOVDD: every GPIO + QSPI pin sourcing together, IIOVDD_MAX (Table 625)", RP_IIOVDD_MAX),
             ("RP2040 USB_VDD, maximum average (Table 637)", RP_USB_VDD_MAX)]
    for f in nl.fitted("flash"):
        if nl.net(f, "8") == rail:
            items.append(("%s ICC program / erase max (W25Q 9.4)" % f, W25_ICC_MAX))
    unknown = []
    seen = set()
    for r, p in nl.non_cap_members(rail, exclude=(rp, ldo)):
        k = nl.kind[r]
        if k in ("tp", "flash") or r in seen:
            continue
        seen.add(r)
        if k == "hub":
            items.append(("%s CH334 on 3.3 V (V5 = VDD33), the hub's maximum (CH334 datasheet p.28)" % r, CH334_I_MAX))
            continue
        if k == "res":
            o = nl.other_end(r, p)[1]
            v = parse_number(nl.value(r), "R")
            if o in nl.power_nets() and o != nl.gnd:
                continue
            if v:
                items.append(("%s %s to %s, other end grounded" % (r, fmt_r(v), nl.label(o)), V_VDD / v))
            continue
        if k == "esd":
            continue                                    # clamp reference, ~nA
        unknown.append((r, k))
    tot = sum(i for _, i in items)
    d = ["loads on %s (upper bounds, never all at once):" % nl.label(rail)] + \
        ["  %5.1f mA  %s" % (i * 1e3, txt) for txt, i in items]
    if unknown:
        status = WARN
        d.append("other parts on the rail, not budgeted: %s" % unknown)
    vin = nl.net(ldo, "1")
    vin_max = nl.net_voltage_max(vin) or V_VBUS_MAX
    p = (vin_max - V_VDD) * tot
    dt = p * AP2112_THETA_JA
    d.append("total <= %.0f mA vs %s IOUT(MAX) >= 600 mA (p.8): %s" % (tot * 1e3, ldo, "OK" if tot <= AP2112_IOUT else
                                                                         "EXCEEDED"))
    if tot > AP2112_IOUT:
        status = FAIL
    d.append("headroom: VBUS 4.75 V (USB 2.0 low end) - %.2f V = %.2f V >> dropout 400 mV max at 600 mA (p.8)"
             % (rv[2], 4.75 - rv[2]))
    d.append("dissipation at this bound: (%.1f V - 3.3 V) x %.0f mA = %.2f W x 184 C/W = +%.0f C; TJ <= +150 C (p.3) for "
             "ambient up to %.0f C" % (vin_max, tot * 1e3, p, dt, 150 - dt))
    if 150 - dt < 40:
        status = WARN if status == PASS else status
        d.append("the SOT25 could overheat in a warm case: give it copper")
    rep.add("Q12", title, status, "RP_budget", d)


def check_rp_gpio_nets(nl, rep):
    status = PASS
    d = []
    pn = nl.power_nets()
    seen = {}
    for pin in sorted(RP_PINS):
        if pin in RP_SUPPLY_PINS or pin == RP_TESTEN:
            continue                                    # supplies share their rails by design (Q03-Q05, Q02)
        net = nl.rppin(pin)
        if net is None:
            continue
        if pin == RP_RUN and net == nl.vdd:
            d.append("RUN tied to IOVDD: allowed when no external reset is needed (1.4.2; Q09)")
            continue
        if net in pn:
            status = FAIL
            d.append("pin %s is on %s" % (rp_label(pin), nl.labels[net]))
        if net in seen:
            status = FAIL
            d.append("pins %s and %s are shorted on net %s" % (rp_label(seen[net]), rp_label(pin), net))
        seen[net] = pin
    used = sorted(p for p in seen.values() if p in RP_GPIO)
    d.append("%d of 30 GPIOs connected: %s" % (len(used), [RP_PINS[p].split("/")[0] for p in used]))
    if status == PASS:
        d.append("XIN/XOUT, SWD, RUN, USB and the six QSPI pins each on a net of their own")
    rep.add("Q13", "no GPIO / signal pin tied to a power rail, no two RP2040 pins shorted together", status, "RP_pins", d)


def check_rp_gpio_overvoltage(nl, rep):
    status = PASS
    d = []
    rv = rp_rail(nl, nl.vdd)
    iovdd = rv[1] if rv else V_VDD                      # the limits follow IOVDD: take the rail's minimum
    lim_op, lim_abs = iovdd + 0.3, iovdd + 0.5
    for pin in sorted(RP_GPIO | set(RP_QSPI.values()) | {RP_RUN, RP_SWCLK, RP_SWDIO}):
        net = nl.rppin(pin)
        if net is None:
            continue
        for ref, p, onet in nl.two_pin_parts_on(net, ("res", "ind", "jumper", "led", "mdiode")):
            k = nl.kind[ref]
            vmax = nl.net_voltage_max(onet)
            if vmax is None or vmax <= V_VDD:
                continue
            if k == "res":
                rtop = parse_number(nl.value(ref), "R")
                rbot = [v for _, v in nl.resistors_between(net, nl.gnd)]
                if not rbot or rtop is None or any(v is None for v in rbot):
                    status = FAIL
                    d.append("pin %s pulled to %s through %s with no divider to GND -> %.1f V on a 3.3 V I/O"
                             % (rp_label(pin), nl.label(onet), ref, vmax))
                    continue
                rb = parallel(*rbot)
                v = vmax * rb / (rtop + rb)
                d.append("pin %s: divider %s / %s from %s -> %.2f V max (VIH max %.1f V, abs max %.1f V)"
                         % (rp_label(pin), fmt_r(rtop), fmt_r(rb), nl.label(onet), v, lim_op, lim_abs))
                if v > lim_abs:
                    status = FAIL
                elif v > lim_op:
                    status = WARN if status == PASS else status
            elif k == "led":
                vf_typ, vf_min, _, _, _ = led_params(nl.parts[ref])
                a, kk, _ = nl.diode_ak(ref)
                if nl.net(ref, a) == onet:
                    v = vmax - vf_min
                    d.append("pin %s: LED %s from %s to the pin -> up to %.2f V when the pin is high-Z"
                             % (rp_label(pin), ref, nl.label(onet), v))
                    if v > lim_op:
                        status = WARN if status == PASS else status
            else:
                status = FAIL
                d.append("pin %s directly bridged to %s by %s" % (rp_label(pin), nl.label(onet), ref))
    if not d:
        d.append("no resistor / LED / jumper from a GPIO, QSPI, RUN or SWD net to VBUS or to the switched 5 V")
    d.append("RP2040 I/O level = IOVDD = 3.3 V: VIH max IOVDD + 0.3 V, abs max IOVDD + 0.5 V (Tables 622 / 625); GPIO0-25, "
             "RUN and SWD are fault tolerant, GPIO26-29 (ADC) are not (Table 614)")
    rep.add("Q14", "no pull-up above IOVDD into an RP2040 pin (divider / LED analysis vs VIH max IOVDD + 0.3 V, abs max "
            "IOVDD + 0.5 V)", status, "RP_io", d)


# ---------------------------------------------- 3.3 V regulator, power rails
def check_ldo(nl, rep):
    ldos = nl.fitted("ldo")
    if not ldos:
        rep.add("L01", "AP2112K-3.3: pin wiring, capacitors, input voltage", SKIP, "AP_pins", [])
        return
    s1 = s2 = s3 = PASS
    d1, d2, d3 = [], [], []
    for ldo in ldos:
        vin, gnd, en, nc, vout = (nl.net(ldo, p) for p in ("1", "2", "3", "4", "5"))
        d1.append("%s: VIN(1) %s | GND(2) %s | EN(3) %s | NC(4) %s | VOUT(5) %s"
                  % (nl.desc(ldo), nl.label(vin), nl.label(gnd), nl.label(en), nl.label(nc), nl.label(vout)))
        for p, role in AP2112_ROLE.items():
            nm = nl.pin_name(ldo, p).upper()
            if nm and nm != role:
                s1 = FAIL
                d1.append("%s pin %s named '%s' but SOT25 pin %s is %s" % (ldo, p, nm, p, role))
        if gnd != nl.gnd:
            s1 = FAIL
            d1.append("%s GND not on ground" % ldo)
        if vin is None or vout is None or vin == vout or nl.gnd in (vin, vout):
            s1 = FAIL
            d1.append("%s VIN/VOUT wiring wrong" % ldo)
        if nc is not None and nl.mems(nc, exclude=ldo):
            s1 = WARN if s1 == PASS else s1
            d1.append("%s NC pin connected to %s (datasheet: No Connection)" % (ldo, nl.label(nc)))
        if en is None:
            s1 = FAIL
            d1.append("%s EN floating: internal 3 MOhm pull-down keeps the regulator OFF" % ldo)
        elif en == vin:
            d1.append("%s EN tied to VIN: always on (VIH >= 1.5 V satisfied for VIN >= 2.5 V)" % ldo)
        else:
            s1 = FAIL if en == nl.gnd else (WARN if s1 == PASS else s1)
            d1.append("%s EN on %s: the 3.3 V rail must be up whenever the cable is in" % (ldo, nl.label(en)))
        cin, cout = nl.cap_list(vin), nl.cap_list(vout)
        tin, tout = nl.cap_total(vin), nl.cap_total(vout)
        d2.append("%s: CIN %s = %s ; COUT %s = %s" % (ldo, [r for r, _ in cin] or "-", fmt_c(tin) if cin else "none",
                                                    [r for r, _ in cout] or "-", fmt_c(tout) if cout else "none"))
        if tin < 1e-6 * 0.999:
            s2 = FAIL
            d2.append("%s: input capacitor >= 1 uF required (p.1/p.2)" % ldo)
        if tout < 1e-6 * 0.999:
            s2 = FAIL
            d2.append("%s: output capacitor >= 1 uF required for stability (p.1 'stable with 1.0 uF', p.2 COUT)" % ldo)
        if vin is not None and vin == nl.vbus:
            d3.append("%s: VIN = VBUS, max %.1f V (USB-C tolerance) <= 6.0 V recommended / 6.5 V abs max; min 4.75 V (USB "
                      "2.0) leaves %.2f V of headroom over 3.3 V >> the dropout (250 mV typ at 600 mA, p.8)"
                      % (ldo, V_VBUS_MAX, 4.75 - V_VDD))
        else:
            s3 = WARN if s3 == PASS else s3
            d3.append("%s: VIN net %s is not VBUS; voltage not verified" % (ldo, nl.label(vin)))
        if vout != nl.vdd:
            s3 = FAIL
            d3.append("%s: its output %s is not the RP2040's 3.3 V rail" % (ldo, nl.label(vout)))
    rep.add("L01", "AP2112K-3.3: VIN/GND/EN/NC/VOUT wiring, EN level", s1, "AP_pins", d1)
    rep.add("L02", "AP2112K-3.3: input and output capacitors >= 1 uF", s2, "AP_pins", d2)
    rep.add("L03", "AP2112K-3.3: input voltage within 2.5-6.0 V, output feeds the RP2040", s3, "AP_limits", d3)


def check_power_nets_distinct(nl, rep):
    pn = nl.power_nets()
    d = ["%s = %s" % (role, net) for net, role in pn.items()]
    status = PASS
    byrole = defaultdict(list)
    for net, role in ((nl.gnd, "GND"), (nl.vbus, "VBUS"), (nl.vdd, "VDD"), (nl.vaud, "VAUD")):
        if net:
            byrole[net].append(role)
    for net, rs in byrole.items():
        if len(rs) > 1:
            status = FAIL
            d.append("net %s carries %s - power rails shorted" % (net, rs))
    # hard bridges between rails (low-value resistors, beads, closed jumpers)
    nets = list(pn)
    for i, a in enumerate(nets):
        for b in nets[i + 1:]:
            for ref, pin, onet in nl.two_pin_parts_on(a, ("res", "ind", "jumper", "tp")):
                if onet != b:
                    continue
                k = nl.kind[ref]
                v = parse_number(nl.value(ref), "R") if k == "res" else None
                if k == "res" and v is not None and v >= 1000:
                    d.append("%s %s between %s and %s (bleeder / divider, fine)" % (ref, fmt_r(v), pn[a], pn[b]))
                else:
                    status = FAIL
                    d.append("%s bridges %s and %s" % (nl.desc(ref), pn[a], pn[b]))
    # supplies behind a ferrite bead: one bead each, or two of them are joined
    beads = defaultdict(list)
    for a in nets:
        for ref, _, onet in nl.two_pin_parts_on(a, ("ind",)) if a != nl.gnd else []:
            beads[onet].append(ref)
    for net, refs in sorted(beads.items(), key=str):
        d.append("%s: %s behind %s" % (net, nl.labels.get(nl.supply_of(net)[0], "?"), refs))
        if len(refs) > 1:
            status = FAIL
            d.append("two beads end on %s: two filtered supplies are shorted together" % net)
    rep.add("P01", "power rails GND / VBUS / VDD (3.3 V) / VAUD (the sound card's 5 V) are distinct nets, no hard bridge "
            "between them, one bead per filtered supply", status, "NETLIST", d)


# ------------------------------------ USB: receptacle, ESD array, data lines
def pin_of(table, name):
    for p, n in table.items():
        if n == name:
            return p
    return None


def ic_net(nl, ref, table, name):
    p = pin_of(table, name)
    return nl.net(ref, p) if p else None


def check_usbc(nl, rep):
    us = nl.refs("usbc")
    if not us:
        rep.add("U01", "USB-C receptacle", SKIP, "USBC", ["no USB-C receptacle"])
        return
    u = us[0]
    status = PASS
    d = ["%s%s" % (nl.desc(u), " - marked DNP in this netlist, pads checked anyway" if nl.dnp(u) else "")]
    pins = nl.parts[u]["pins"]
    groups = defaultdict(list)
    for p in pins:
        groups[USBC_ROLE.get(p, "SHIELD")].append(p)
    vbus_nets = {nl.net(u, p) for p in groups["VBUS"]}
    gnd_nets = {nl.net(u, p) for p in groups["GND"]}
    d.append("VBUS pads %s -> %s ; GND pads %s -> %s" % (groups["VBUS"], [nl.label(n) for n in vbus_nets],
                                                        groups["GND"], [nl.label(n) for n in gnd_nets]))
    if not groups["VBUS"] or vbus_nets != {nl.vbus}:
        status = FAIL
        d.append("all VBUS pads must be on the VBUS net")
    if not groups["GND"] or gnd_nets != {nl.gnd}:
        status = FAIL
        d.append("all GND pads must be on ground")
    for role in ("D+", "D-"):
        nets = {nl.net(u, p) for p in groups[role]}
        if len(nets) != 1 or None in nets:
            status = FAIL
            d.append("%s pads %s must be on one net (both orientations of the plug), found %s" % (role, groups[role], nets))
    dpn = {nl.net(u, p) for p in groups["D+"]}
    dnn = {nl.net(u, p) for p in groups["D-"]}
    if dpn & dnn:
        status = FAIL
        d.append("D+ and D- shorted")
    for role in ("CC1", "CC2"):
        for p in groups[role]:
            net = nl.net(u, p)
            rs = nl.resistors_between(net, nl.gnd) if net else []
            others = [(r, q) for r, q in nl.mems(net, exclude=u)] if net else []
            if len(rs) == 1 and 4.59e3 <= (rs[0][1] or 0) <= 5.61e3 and len(others) == 1:
                d.append("%s (%s): Rd %s %s to GND (USB-C sink, 5.1k +-10 %%)" % (role, p, rs[0][0], fmt_r(rs[0][1])))
            else:
                status = FAIL
                d.append("%s (%s): needs exactly one 5.1k pull-down to GND, found %s / other %s" % (role, p, rs, others))
    for p in groups["SBU"]:
        if nl.net(u, p) is not None and nl.mems(nl.net(u, p), exclude=u):
            status = FAIL
            d.append("SBU pad %s connected to %s - must stay open" % (p, nl.label(nl.net(u, p))))
    if groups["SBU"]:
        d.append("SBU pads %s unconnected" % groups["SBU"])
    sh = groups["SHIELD"]
    if sh:
        shn = {nl.net(u, p) for p in sh}
        if shn == {nl.gnd}:
            d.append("shield pads %s -> GND" % sh)
        elif shn <= {None} or all(not nl.mems(n, exclude=u) for n in shn if n):
            status = WARN if status == PASS else status
            d.append("shield pads %s floating: tie them to GND for ESD and EMI" % sh)
        else:
            status = FAIL
            d.append("shield pads on %s" % [nl.label(n) for n in shn])
    else:
        d.append("no shield pad in the symbol")
    rep.add("U01", "USB-C receptacle: VBUS/GND/D+/D- pads, 5.1k on CC1 and CC2, SBU open, shield", status, "USBC", d)


def usb_role(nl, ref, pin):
    """'D+' / 'D-' for a USB data pin of a known part (RP2040, codec, hub, receptacle), else None."""
    k = nl.kind[ref]
    if k == "codec":
        return {"USBDP": "D+", "USBDM": "D-"}.get(HS100B_PINS.get(str(pin)))
    if k == "rp2040":
        return {str(RP_USB_DP): "D+", str(RP_USB_DM): "D-"}.get(str(pin))
    if k == "usbc":
        return USBC_ROLE.get(str(pin)) if USBC_ROLE.get(str(pin)) in ("D+", "D-") else None
    if k == "hub":
        n = CH334P_PINS.get(str(pin), "")
        if re.fullmatch(r"DP[1-4U]", n):
            return "D+"
        if re.fullmatch(r"DM[1-4U]", n):
            return "D-"
    return None


def receptacle_data_nets(nl):
    """(D+ net, D- net) of the USB-C receptacle, or (None, None)."""
    u = nl.first("usbc")
    if not u:
        return None, None
    out = []
    for role in ("D+", "D-"):
        nets = {nl.net(u, p) for p, r in USBC_ROLE.items() if r == role and p in nl.parts[u]["pins"]}
        out.append(nets.pop() if len(nets) == 1 else None)
    return tuple(out)


def check_esd(nl, rep):
    es = nl.fitted("esd")
    if not es:
        rep.add("U02", "USBLC6-2SC6 ESD array", SKIP, "USBLC6", ["no ESD array"])
        return
    status = PASS
    d = []
    # the array protects the lines where ESD enters: the receptacle's D+/D- = the hub's upstream lines
    dp, dn = receptacle_data_nets(nl)
    for e in es:
        n = {p: nl.net(e, p) for p in USBLC6_ROLE}
        d.append("%s: 1 %s | 2 %s | 3 %s | 4 %s | 5 %s | 6 %s" % ((nl.desc(e),) + tuple(nl.label(n[p]) for p in "123456")))
        for p, role in USBLC6_ROLE.items():
            nm = nl.pin_name(e, p).upper().replace(" ", "")
            if nm and nm != role.replace("IO", "I/O") and nm != role:
                status = FAIL
                d.append("pin %s named '%s', datasheet %s" % (p, nm, role))
        if n["1"] != n["6"] or n["1"] is None:
            status = FAIL
            d.append("pins 1 and 6 are the same line (I/O1) and must be on one net")
        if n["3"] != n["4"] or n["3"] is None:
            status = FAIL
            d.append("pins 3 and 4 are the same line (I/O2) and must be on one net")
        if n["1"] == n["3"]:
            status = FAIL
            d.append("I/O1 and I/O2 shorted")
        if not dp or not dn or {n["1"], n["3"]} != {dp, dn}:
            status = FAIL
            d.append("I/O lines must be the receptacle's D+ and D- nets (%s, %s): the array belongs at the connector "
                     "(p.5-6)" % (dp, dn))
        else:
            d.append("I/O1/I/O2 on the receptacle's D+/D- nets (%s, %s) = the hub's upstream lines (U03)" % (dp, dn))
        if n["2"] != nl.gnd:
            status = FAIL
            d.append("pin 2 must be GND")
        if n["5"] == nl.vbus:
            d.append("pin 5 on VBUS: rail-to-rail clamp referenced to 5 V (VBR 6 V min, leakage 150 nA at 5.25 V)")
        elif n["5"] == nl.vdd:
            d.append("pin 5 on VDD 3.3 V (also a valid reference)")
        else:
            status = FAIL
            d.append("pin 5 (VBUS) must be on VBUS or VDD, found %s" % nl.label(n["5"]))
    rep.add("U02", "USBLC6-2SC6 at the receptacle: I/O1 = pins 1+6, I/O2 = pins 3+4 on the connector D+/D-, "
            "pin 2 GND, pin 5 VBUS", status, "USBLC6", d)


def follow_usb_line(nl, net, hub):
    """From a hub downstream data net: devices reached directly or through ONE series resistor, plus the
    series resistors, the shunt capacitors to GND and anything else found on the way."""
    devs, series, caps, other = [], [], [], []

    def scan(n, came_from):
        for r, p in nl.mems(n):
            if r in (hub, came_from):
                continue
            k = nl.kind[r]
            if k in ("codec", "rp2040") and usb_role(nl, r, p):
                devs.append((r, p, came_from))
            elif k == "cap" and len(nl.pins_of(r)) == 2 and nl.other_end(r, p)[1] == nl.gnd:
                caps.append((r, parse_number(nl.value(r), "F")))
            elif k == "res" and len(nl.pins_of(r)) == 2 and came_from is None:
                o, onet = nl.other_end(r, p)
                series.append((r, parse_number(nl.value(r), "R")))
                if onet is not None:
                    scan(onet, r)
            else:
                other.append((r, p))
    scan(net, None)
    return devs, series, caps, other


def check_usb_topology(nl, rep):
    title = ("USB through the hub: receptacle -> ESD -> hub upstream DPU/DMU; each used downstream port a D+/D- "
             "pair to one device; only datasheet-allowed series parts")
    hubs = nl.fitted("hub")
    if not hubs:
        rep.add("U03", title, SKIP, "CH_usb", ["no USB hub"])
        return
    h = hubs[0]
    status = PASS
    d = []
    up_p, up_m = ic_net(nl, h, CH334P_PINS, "DPU"), ic_net(nl, h, CH334P_PINS, "DMU")
    rdp, rdn = receptacle_data_nets(nl)
    d.append("%s upstream: DPU(12) -> %s ; DMU(11) -> %s" % (nl.desc(h), nl.label(up_p), nl.label(up_m)))
    if rdp is None or rdn is None:
        status = FAIL
        d.append("no USB-C receptacle D+/D- nets (or A6/B6, A7/B7 split): the upstream port has no host side")
    elif (up_p, up_m) == (rdn, rdp):
        status = FAIL
        d.append("SWAPPED: DPU on the receptacle D- and DMU on D+")
    elif (up_p, up_m) != (rdp, rdn):
        status = FAIL
        d.append("DPU/DMU must be the receptacle D+/D- nets (%s / %s)" % (rdp, rdn))
    else:
        d.append("receptacle A6/B6 -> DPU, A7/B7 -> DMU; 1.5 kOhm upstream pull-up inside the hub (CH334 p.1)")
    for net, nm in ((up_p, "DPU"), (up_m, "DMU")):
        if net is None:
            continue
        extra = [(r, p) for r, p in nl.mems(net) if r != h and nl.kind[r] not in ("usbc", "esd", "tp")]
        if extra:
            status = FAIL
            d.append("%s net also carries %s: only the receptacle, the ESD array and the hub belong there" % (nm, extra))
        if not any(nl.kind[r] == "esd" for r, _ in nl.mems(net)):
            status = WARN if status == PASS else status
            d.append("%s has no ESD array: CH334 p.29 6.5 advises ESD protection on every USB signal" % nm)
    # series resistor each device wants on its two lines: (min, max, words)
    wants = {"rp2040": (24.3, 29.7, "27 Ohm series termination, RP2040 datasheet 1.4.2 / Table 620"),
             "codec": (15.0, 47.0, "22-39 Ohm in the C-Media documents")}
    seen_dev = defaultdict(list)
    for k in "1234":
        pp, pm = pin_of(CH334P_PINS, "DP" + k), pin_of(CH334P_PINS, "DM" + k)
        np_, nm_ = nl.net(h, pp), nl.net(h, pm)
        if np_ is None and nm_ is None:
            d.append("port %s (DP%s pin %s / DM%s pin %s): unused, left open (host pull-downs inside, CH334 p.1)"
                     % (k, k, pp, k, pm))
            continue
        if np_ is None or nm_ is None:
            status = FAIL
            d.append("port %s half connected: DP%s -> %s, DM%s -> %s" % (k, k, nl.label(np_), k, nl.label(nm_)))
            continue
        res = {line: follow_usb_line(nl, net, h) for line, net in (("DP", np_), ("DM", nm_))}
        devs = {line: res[line][0] for line in res}
        if len(devs["DP"]) != 1 or len(devs["DM"]) != 1 or devs["DP"][0][0] != devs["DM"][0][0]:
            status = FAIL
            d.append("port %s: DP%s reaches %s, DM%s reaches %s - expected the two lines of ONE device"
                     % (k, k, [(r, p) for r, p, _ in devs["DP"]], k, [(r, p) for r, p, _ in devs["DM"]]))
            continue
        dev = devs["DP"][0][0]
        rp, rm = usb_role(nl, dev, devs["DP"][0][1]), usb_role(nl, dev, devs["DM"][0][1])
        seen_dev[dev].append(k)
        kind = nl.kind[dev]
        line_txt = "port %s -> %s %s" % (k, kind, nl.desc(dev))
        if (rp, rm) != ("D+", "D-"):
            status = FAIL
            d.append("%s: SWAPPED - DP%s meets the device %s pin, DM%s its %s pin" % (line_txt, k, rp, k, rm))
            continue
        lo, hi, words = wants[kind]
        problems, notes = [], []
        for line in ("DP", "DM"):
            _, series, caps, other = res[line]
            if other:
                problems.append("%s%s also meets %s" % (line, k, other))
            if len(series) != 1:
                problems.append("%s%s: %d series resistors, one wanted (%s)" % (line, k, len(series), words))
            for r, v in series:
                if v is None or not (lo <= v <= hi):
                    problems.append("%s%s: series resistor %s = %s (%s)" % (line, k, r, fmt_r(v), words))
                else:
                    notes.append("%s%s via %s %s Ohm" % (line, k, r, fmt_r(v)))
            for r, c in caps:
                if kind == "rp2040" or c is None or c > 101e-12:
                    problems.append("%s%s: %s %s to GND" % (line, k, r, fmt_c(c)))
        if problems:
            status = FAIL
            d.append("%s: %s" % (line_txt, "; ".join(problems)))
        else:
            d.append("%s: D+ <- DP%s, D- <- DM%s ; %s (%s)" % (line_txt, k, k, "; ".join(notes), words))
    for dev, ports in seen_dev.items():
        if len(ports) > 1:
            status = FAIL
            d.append("%s is on several ports %s" % (dev, ports))
    for dev in [nl.rp] + nl.fitted("codec"):
        if dev and dev not in seen_dev:
            status = FAIL
            d.append("%s is not on any downstream port" % nl.desc(dev))
    rep.add("U03", title, status, SRC["CH_usb"] + "; " + SRC["RP_usb"], d)


# ---------------------------------------------------------------- CH334P hub
def check_hub_power(nl, rep):
    title = ("CH334P: pinout, GND pad, supply (V5 = VDD33 = the 3.3 V rail, or V5 on VBUS and VDD33 the internal LDO's "
             "output) and its capacitors")
    hubs = nl.fitted("hub")
    if not hubs:
        rep.add("H01", title, SKIP, "CH_power", ["no CH334/CH335 hub"])
        return
    status = PASS
    d = []
    for h in hubs:
        mism = nl.name_mismatches(h, CH334P_PINS, {"RESET#/CDP": ("RESET#", "RESET", "RST#", "RESET#CDP")})
        if mism:
            status = FAIL
            d += ["%s %s (p.2 Fig.1-1)" % (h, m) for m in mism]
        eps = {p: nl.net(h, p) for p in nl.extra_pins(h, CH334P_PINS)}
        if not eps:
            status = FAIL
            d.append("%s: no exposed-pad pin in the symbol - on the CH334P the pad (pin 0) is the ONLY ground" % h)
        elif any(n != nl.gnd for n in eps.values()):
            status = FAIL
            d.append("%s exposed pad %s must be GND (pin 0 = GND, the only ground of the QFN-16)" % (h, eps))
        else:
            d.append("%s exposed pad %s -> GND (the CH334P's only ground pin)" % (h, list(eps)))
        v5, v33 = ic_net(nl, h, CH334P_PINS, "V5"), ic_net(nl, h, CH334P_PINS, "VDD33")
        d.append("%s: V5(15) -> %s ; VDD33(16) -> %s" % (nl.desc(h), nl.label(v5), nl.label(v33)))
        if v5 is None or v33 is None:
            status = FAIL
            d.append("V5 and VDD33 must both be connected")
            continue
        five = v5 in (nl.vbus, nl.vaud) and v5 is not None
        if five and v33 not in nl.power_nets():
            d.append("internal LDO in use: V5 from %s (USB 2.0 VBUS 4.75-5.25 V inside 4.5-5.25 V, p.19 4.2; "
                     "a USB-C source may give up to %.1f V = the V5 absolute maximum of 5.5 V, p.19 4.1)"
                     % (nl.labels.get(v5, v5), V_VBUS_MAX))
        elif v5 == v33 and v5 == nl.vdd and v5 is not None:
            d.append("V5 = VDD33 = the 3.3 V rail, the embedded-hub supply suggested on p.28 6.4: internal LDO bypassed; "
                     "3.25-3.35 V inside 3.15-3.5 V (p.19 4.2)")
        elif five:
            status = FAIL
            d.append("V5 on 5 V but VDD33 tied to the %s rail: the LDO output would fight that rail (VDD33 is either "
                     "the LDO output or, with V5 also on 3.3 V, the 3.3 V input - p.4 Table 1-3)" % nl.labels[v33])
        else:
            status = FAIL
            d.append("V5 must be the USB 5 V (bus-powered, p.26 6.1) or, together with VDD33, a 3.3 V rail (p.28 6.4)")
        c5 = nl.cap_total(v5)
        d.append("capacitance on V5's net %s (%s); the hub's own ones measured in G01" % (
            fmt_c(c5), [r for r, _ in nl.cap_list(v5)]))
        if c5 < 1e-6 * 0.999:
            status = FAIL
            d.append("V5 needs 1 uF or more (p.4 Table 1-3)")
        if v33 != v5:
            caps = nl.cap_list(v33)
            c33 = sum(c for _, c in caps if c)
            has_big = any(c and c >= 9.9e-6 for _, c in caps)
            has_small = any(c and c <= 0.11e-6 for _, c in caps)
            d.append("VDD33 capacitors %s = %s" % ([(r, fmt_c(c)) for r, c in caps], fmt_c(c33)))
            if c33 < 1e-6 * 0.999:
                status = FAIL
                d.append("VDD33 needs 0.1 uF + 10 uF, or at least 1 uF (p.4 Table 1-3)")
            elif has_big and has_small:
                d.append("0.1 uF + 10 uF as in p.4 / p.26 6.1 (10 uF or more also helps against hot-plug dips, p.26)")
            else:
                d.append(">= 1 uF: the minimum option of p.4")
            load = nl.non_cap_members(v33, exclude=(h,))
            load = [x for x in load if nl.kind[x[0]] != "tp"]
            if load and five:
                status = WARN if status == PASS else status
                d.append("VDD33 also feeds %s: the internal LDO supplies at most 20 mA to outside loads (p.19 4.2)" % load)
    rep.add("H01", title, status, "CH_power", d)


def check_hub_crystal(nl, rep):
    title = "CH334P clock: 12 MHz crystal between XI and XO, no external load capacitors (~16 pF inside), case to GND"
    hubs = nl.fitted("hub")
    if not hubs:
        rep.add("H02", title, SKIP, "CH_xtal", ["no CH334/CH335 hub"])
        return
    status = PASS
    d = []
    for h in hubs:
        xi, xo = ic_net(nl, h, CH334P_PINS, "XI"), ic_net(nl, h, CH334P_PINS, "XO")
        d.append("%s: XI(2) -> %s ; XO(1) -> %s" % (nl.desc(h), nl.label(xi), nl.label(xo)))
        if xo is None and xi == nl.gnd:
            status = WARN
            d.append("crystal-free wiring (XO open, XI to GND): works only on parts ordered with that option (p.27 6.2)")
            continue
        if xi is None or xo is None or xi == xo:
            status = FAIL
            d.append("XI/XO need a 12 MHz crystal between them (p.4 Table 1-3) or the crystal-free wiring (p.27)")
            continue
        xts = [r for r in nl.fitted("xtal") if {xi, xo} <= {nl.net(r, p) for p in nl.pins_of(r)}]
        if len(xts) != 1:
            status = FAIL
            d.append("expected one crystal between XI and XO, found %s" % xts)
            continue
        y = xts[0]
        f = re.search(r"(\d+(?:[.,]\d+)?)\s*MHZ", nl.value(y).upper())
        fmhz = float(f.group(1).replace(",", ".")) if f else None
        want = 24.0 if "CH334X" in nl.value(h).upper() else 12.0
        if fmhz is None or abs(fmhz - want) > 0.001:
            status = FAIL
            d.append("%s value '%s': the %s needs a %g MHz crystal (p.4)" % (y, nl.value(y), nl.value(h), want))
        else:
            d.append("%s %s between XI and XO" % (nl.desc(y), nl.value(y)))
        if {nl.net(y, "1"), nl.net(y, "3")} != {xi, xo}:
            status = FAIL
            d.append("%s: the crystal of a four-pad 3225 case is on pads 1 and 3 (2 and 4 are the case)" % y)
        for p in nl.pins_of(y):
            n = nl.net(y, p)
            if n not in (xi, xo, nl.gnd, None):
                status = FAIL
                d.append("%s pin %s (case) on %s - case pads go to GND or stay open" % (y, p, nl.label(n)))
        for net, nm in ((xi, "XI"), (xo, "XO")):
            caps = nl.cap_list(net)
            if caps:
                status = WARN if status == PASS else status
                d.append("%s has external load capacitors %s: XI/XO already have ~16 pF inside, p.26 6.1 advises "
                         "none" % (nm, caps))
            extra = [(r, p) for r, p in nl.mems(net) if r not in (h, y) and nl.kind[r] != "cap"]
            if extra:
                status = FAIL
                d.append("%s also connects %s - oscillator pins carry only the crystal" % (nm, extra))
        d.append("no load capacitors (p.26: ~16 pF built in) -> load ~ 16 pF / 2 + 2-3 pF stray = 10-11 pF; the "
                 "crystal is sold as a 20 pF one: with a typical C1 of 5 fF and C0 of 2 pF it runs +50..+100 ppm fast, "
                 "inside the +-500 ppm of USB high speed (USB 2.0 7.1.11)")
    rep.add("H02", title, status, "CH_xtal", d)


def check_hub_cfg(nl, rep):
    title = "CH334P RESET#/CDP and PGANG left open (or legally driven), unused downstream ports open"
    hubs = nl.fitted("hub")
    if not hubs:
        rep.add("H03", title, SKIP, "CH_cfg", ["no CH334/CH335 hub"])
        return
    status = PASS
    d = []
    for h in hubs:
        rst = ic_net(nl, h, CH334P_PINS, "RESET#/CDP")
        pg = ic_net(nl, h, CH334P_PINS, "PGANG")
        if rst is None:
            d.append("%s RESET#/CDP(13) open: internal power-on reset and ~25 kOhm pull-up, CDP off, low-power sleep "
                     "allowed (p.4 'leave fully floating'; p.11 Table 3-2)" % h)
        elif rst == nl.gnd:
            status = FAIL
            d.append("RESET#/CDP tied to GND: the hub is held in reset (p.11 Table 3-2)")
        elif rst in nl.power_nets():
            status = WARN if status == PASS else status
            d.append("RESET#/CDP tied to %s: CDP charging mode on and low-power sleep off (p.11 Table 3-2); p.4 "
                     "asks to leave it floating" % nl.labels[rst])
        else:
            others = nl.mems(rst, exclude=h)
            gp = [p for r, p in others if r == nl.rp]
            dio = [r for r, p in others if nl.kind[r] == "mdiode"]
            if gp:
                status = WARN if status == PASS else status
                d.append("RESET#/CDP driven straight by the RP2040's pad %s: a high level at power-up turns CDP on and "
                         "sleep off (p.11); Fig.3-2-2 puts a Schottky in series" % gp)
            elif dio:
                d.append("RESET#/CDP driven through %s (p.11 Fig.3-2-2)" % dio)
            else:
                status = WARN if status == PASS else status
                d.append("RESET#/CDP on %s with %s: p.4 asks to leave it floating unless a reset is needed"
                         % (nl.label(rst), others))
        if pg is None:
            d.append("PGANG(14) open: internal pull-up (default configuration); it turns into a status output after "
                     "reset (p.5)")
        elif pg in nl.power_nets():
            status = FAIL
            d.append("PGANG tied to %s: it becomes an output after reset (p.5), a hard tie fights it; use a resistor"
                     % nl.labels[pg])
        else:
            pulls = nl.resistors_between(pg, nl.gnd)
            if pulls and len(nl.mems(pg, exclude=h)) == len(pulls):
                d.append("PGANG pulled down by %s: individual over-current mode (p.5)" % pulls)
            else:
                status = WARN if status == PASS else status
                d.append("PGANG on %s with %s" % (nl.label(pg), nl.mems(pg, exclude=h)))
        for k in "1234":
            nets = [ic_net(nl, h, CH334P_PINS, "DP" + k), ic_net(nl, h, CH334P_PINS, "DM" + k)]
            if nets == [None, None]:
                d.append("port %s unused: DP%s/DM%s open (pull-downs inside, p.1)" % (k, k, k))
    rep.add("H03", title, status, "CH_cfg", d)


# ------------------------------------------------------------- HS-100B codec
def strap_level(nl, c, name):
    """Level of an HS-100B configuration input: ('L' | 'H' | '?' | '5V', how)."""
    net = ic_net(nl, c, HS100B_PINS, name)
    if net is None:
        return ("L", "open (internal pull-down)") if HS100B_STRAPS[name] == "PD" else \
            ("?", "open, and the pin has no internal pull")
    reg33 = ic_net(nl, c, HS100B_PINS, "DREG33")

    def rail(n):
        if n == nl.gnd:
            return "L"
        if n in (reg33, nl.vdd):
            return "H"
        return "5V" if (nl.net_voltage_nom(n) or 0) > 3.6 else None
    if rail(net):
        return rail(net), "tied to %s" % nl.label(net)
    pulls = [(rail(o), r) for r, p, o in nl.two_pin_parts_on(net, ("res",)) if rail(o)]
    if len(pulls) == 1:
        return pulls[0][0], "pulled by %s" % pulls[0][1]
    return "?", "on %s" % nl.label(net)


def mic_used(nl, c):
    micin = ic_net(nl, c, HS100B_PINS, "MICIN")
    return micin is not None and bool(nl.mems(micin, exclude=c))


def check_codec_supply(nl, rep):
    title = "HS-100B supply: AVDD/DVDD on a 4.5-5.5 V rail (through ferrite beads), DVSS/AVSS on GND, decoupling"
    cs = nl.fitted("codec")
    if not cs:
        rep.add("A01", title, SKIP, "HS_power", ["no HS-100B"])
        return
    status = PASS
    d = []
    for c in cs:
        mism = nl.name_mismatches(c, HS100B_PINS)
        if mism:
            status = FAIL
            d += ["%s %s (p.6-7)" % (c, m) for m in mism]
        for p, nm in HS100B_PINS.items():
            if nm in ("DVSS", "AVSS") and nl.net(c, p) != nl.gnd:
                status = FAIL
                d.append("%s pin %s (%s) must be on GND, found %s" % (c, p, nm, nl.label(nl.net(c, p))))
        avdd = {nl.net(c, p) for p, nm in HS100B_PINS.items() if nm == "AVDD"}
        if len(avdd) != 1 or None in avdd:
            status = FAIL
            d.append("AVDD pins 29 and 34 must both be on one supply net, found %s" % [nl.label(n) for n in avdd])
            continue
        for net, nm in ((avdd.pop(), "AVDD"), (ic_net(nl, c, HS100B_PINS, "DVDD"), "DVDD")):
            rail, bead = nl.supply_of(net)
            if rail is None:
                status = FAIL
                d.append("%s on %s: not supplied from a 4.5-5.5 V rail (p.15 7.2)" % (nm, nl.label(net)))
                continue
            d.append("%s %s <- %s%s: 4.75-5.25 V (USB 2.0) through the load switch, inside 4.5-5.5 V, abs max 6 V "
                     "(p.15)" % (nm, nl.label(net), nl.labels.get(rail, rail),
                                 (" via bead %s" % bead) if bead else " directly"))
            caps = nl.cap_list(net)
            tot = sum(x for _, x in caps if x)
            small = [r for r, x in caps if x and x <= 0.11e-6]
            d.append("%s capacitors %s = %s (4.7 uF + 0.1 uF per supply in the reference designs)" % (
                nm, [(r, fmt_c(x)) for r, x in caps], fmt_c(tot)))
            if not caps:
                status = FAIL
                d.append("%s has no decoupling capacitor at the pin side%s" % (nm, " of the bead" if bead else ""))
            elif tot < 4.7e-6 * 0.999 or not small:
                status = WARN if status == PASS else status
                d.append("%s: less than the reference designs' 4.7 uF + 0.1 uF" % nm)
        d.append("current 37.25 mA typ, 1.58 mA in USB suspend; ambient -15 to 70 C (p.15)")
    rep.add("A01", title, status, "HS_power", d)


def check_codec_regs(nl, rep):
    title = ("HS-100B regulator/reference pins: DREG18 1 uF, DREG33 0.1 uF, AREG36 10 uF, VREF 10 uF, LOBS 10 uF, "
             "no external load")
    cs = nl.fitted("codec")
    if not cs:
        rep.add("A02", title, SKIP, "HS_power", ["no HS-100B"])
        return
    status = PASS
    d = []
    # the HS-100B datasheet asks for external capacitors without giving values: these are the CM108B's (HS_power)
    spec = [("DREG18", 1e-6, "1.8 V core regulator"),
            ("DREG33", 0.1e-6, "3.3 V regulator"),
            ("AREG36", 10e-6, "3.6 V analog regulator"),
            ("VREF", 10e-6, "band gap, 1.75 V: 'external decoupling capacitor' (p.6)"),
            ("LOBS", 10e-6, "line-out bias, 1.75 V")]
    for c in cs:
        own = [ic_net(nl, c, HS100B_PINS, name) for name, _, _ in spec]
        if len(set(own)) != len(own):
            status = FAIL
            d.append("two of these outputs are on one net: %s" % dict(zip([s[0] for s in spec], map(nl.label, own))))
        for name, ref_c, why in spec:
            net = ic_net(nl, c, HS100B_PINS, name)
            if net is None:
                status = FAIL
                d.append("%s unconnected: needs its capacitor (%s)" % (name, why))
                continue
            caps = nl.cap_list(net)
            tot = sum(x for _, x in caps if x)
            others = [(r, p) for r, p in nl.non_cap_members(net, exclude=(c,))]
            d.append("%s(%s) -> %s: %s to GND (%s)" % (name, pin_of(HS100B_PINS, name), nl.label(net),
                                                      [(r, fmt_c(x)) for r, x in caps] or "none", why))
            if net == nl.gnd or nl.supply_of(net)[0]:
                status = FAIL
                d.append("  %s is a regulator/reference output and must not sit on a supply" % name)
            elif not caps:
                status = FAIL
                d.append("  no capacitor to GND")
            elif tot < 0.5 * ref_c:
                status = WARN if status == PASS else status
                d.append("  %s is well below the reference value %s" % (fmt_c(tot), fmt_c(ref_c)))
            if others:
                status = FAIL
                d.append("  %s also connects %s: only its capacitor and the codec's own straps belong there" % (name, others))
    rep.add("A02", title, status, "HS_power", d)


def check_codec_cfg(nl, rep):
    title = "HS-100B configuration pins: TEST low, MODE low (headset: playback + recording), PWRSEL and MSEL tied, <= 3.3 V"
    cs = nl.fitted("codec")
    if not cs:
        rep.add("A03", title, SKIP, "HS_cfg", ["no HS-100B"])
        return
    status = PASS
    d = []
    for c in cs:
        lv = {nm: strap_level(nl, c, nm) for nm in HS100B_STRAPS}
        d.append("%s: %s" % (c, ", ".join("%s=%s (%s)" % (nm, l, how) for nm, (l, how) in lv.items())))
        for nm, (l, how) in lv.items():
            if l == "5V":
                status = FAIL
                d.append("%s %s: a 3.3 V input ('H: Pull Up to 3.3V', p.6-7)" % (nm, how))
            elif l == "?":
                status = FAIL
                d.append("%s has no defined level (%s): MODE, PWRSEL and MSEL have no internal pull (p.6-7)" % (nm, how))
        if lv["TEST"][0] == "H":
            status = FAIL
            d.append("TEST high = test mode (p.6): must be low for normal operation")
        if mic_used(nl, c) and lv["MODE"][0] != "L":
            status = FAIL
            d.append("MICIN is wired but MODE is high = speaker mode: no recording function is declared to the host "
                     "(p.13 6.2)")
        mode = {"L": "headset (playback + recording)", "H": "speaker (playback only)"}.get(lv["MODE"][0], "?")
        pw = {("L", "H"): "100 mA bus-powered", ("L", "L"): "500 mA bus-powered",
              ("H", "H"): "100 mA self-powered", ("H", "L"): "500 mA bus-powered"}.get((lv["MODE"][0], lv["PWRSEL"][0]), "?")
        d.append("result: %s, %s (p.13 6.2), mixer %s" % (
            mode, pw, "present, muted by default" if lv["MSEL"][0] == "H" else "absent"))
        if pw.startswith("500"):
            status = WARN if status == PASS else status
            d.append("the codec would ask the hub for 500 mA; the hub is bus-powered (100 mA per port)")
        for p, nm in HS100B_PINS.items():
            if nm in HS100B_OPEN_OK and nl.net(c, p) in nl.power_nets():
                status = FAIL
                d.append("pin %s %s tied to %s" % (p, nm, nl.labels[nl.net(c, p)]))
    rep.add("A03", title, status, "HS_cfg", d)


def check_codec_usb(nl, rep):
    title = "HS-100B USBDP/USBDM: one 22-39 Ohm series resistor each to a USB port, no external D+ pull-up"
    cs = nl.fitted("codec")
    if not cs:
        rep.add("A04", title, SKIP, "HS_usb", ["no HS-100B"])
        return
    status = PASS
    d = []
    for c in cs:
        for p, role in ((pin_of(HS100B_PINS, "USBDP"), "D+"), (pin_of(HS100B_PINS, "USBDM"), "D-")):
            net = nl.net(c, p)
            d.append("%s %s (%s) -> %s" % (c, HS100B_PINS[p], p, nl.label(net)))
            if net is None or net in nl.power_nets():
                status = FAIL
                d.append("  a data pin must reach the USB port")
                continue
            ports, series = [], []
            for r, pin in nl.mems(net, exclude=c):
                rl = usb_role(nl, r, pin)
                if rl:
                    ports.append((r, pin, rl, None))
                elif nl.kind[r] == "res" and len(nl.pins_of(r)) == 2:
                    o, onet = nl.other_end(r, pin)
                    v = parse_number(nl.value(r), "R")
                    if onet in nl.power_nets() or onet == ic_net(nl, c, HS100B_PINS, "DREG33"):
                        status = FAIL
                        d.append("  %s %s to %s: the D+ pull-up is inside the PHY, an external one breaks the USB "
                                 "termination" % (r, fmt_r(v), nl.label(onet)))
                        continue
                    far = [(r2, p2, usb_role(nl, r2, p2)) for r2, p2 in nl.mems(onet, exclude=r) if usb_role(nl, r2, p2)]
                    if far:
                        ports.append((far[0][0], far[0][1], far[0][2], (r, v)))
                        series.append((r, v))
                    else:
                        status = FAIL
                        d.append("  %s leads to %s (no USB port pin there)" % (r, nl.label(onet)))
                elif nl.kind[r] != "tp":
                    status = FAIL
                    d.append("  %s.%s (%s) on the data line" % (r, pin, nl.kind[r]))
            if len(ports) != 1:
                status = FAIL
                d.append("  expected exactly one USB port pin (hub DPn/DMn or receptacle), found %s" % ports)
                continue
            r2, p2, rl, ser = ports[0]
            if rl != role:
                status = FAIL
                d.append("  SWAPPED: codec %s meets the %s line of %s (pin %s)" % (role, rl, r2, p2))
            if ser is None:
                status = WARN if status == PASS else status
                d.append("  no series resistor (22 Ohm in the reference designs, for PHY impedance matching)")
            elif ser[1] is None or not (15.0 <= ser[1] <= 47.0):
                status = FAIL
                d.append("  series %s %s outside the 22-39 Ohm of the reference designs" % (ser[0], fmt_r(ser[1])))
            else:
                d.append("  %s %s Ohm in series to %s pin %s (%s)" % (
                    ser[0], fmt_r(ser[1]), r2, p2, CH334P_PINS.get(p2, p2) if nl.kind[r2] == "hub" else rl))
    rep.add("A04", title, status, "HS_usb", d)


def check_codec_lineout(nl, rep):
    title = "HS-100B LOL/LOR AC-coupled into the amplifier (LOL -> INL-, LOR -> INR-); LOBS only decoupled"
    cs = nl.fitted("codec")
    if not cs or not nl.fitted("hpamp"):
        rep.add("A05", title, SKIP, "HS_audio", ["no HS-100B, or no amplifier behind it"])
        return
    status = PASS
    d = []
    for c in cs:
        for nm, want in (("LOL", "INL-"), ("LOR", "INR-")):
            net = ic_net(nl, c, HS100B_PINS, nm)
            mem = nl.mems(net, exclude=c) if net else []
            caps = [(r, p) for r, p in mem if nl.kind[r] == "cap" and nl.other_end(r, p)[1] not in (nl.gnd, None)]
            if any(nl.kind[r] == "hpamp" for r, _ in mem):
                status = FAIL
                d.append("%s DC-coupled to the amplifier: the line out sits at 1.75 V (p.6), an input capacitor is "
                         "required (PAM8908 p.8)" % nm)
                continue
            if len(caps) != 1 or len(mem) != 1:
                status = FAIL
                d.append("%s: expected one series coupling capacitor and nothing else, found %s" % (nm, mem))
                continue
            cref, cp = caps[0]
            far = nl.other_end(cref, cp)[1]
            hits = [(r, PAM8908_PINS.get(p, "?")) for r, p in nl.mems(far, exclude=cref) if nl.kind[r] == "hpamp"]
            if hits != [(nl.fitted("hpamp")[0], want)]:
                status = FAIL
                d.append("%s -> %s %s -> %s reaches %s, expected %s (single-ended signal into the inverting input)"
                         % (nm, cref, nl.value(cref), nl.label(far), hits, want))
            else:
                d.append("%s -> %s %s (series) -> %s %s" % (nm, cref, nl.value(cref), hits[0][0], want))
        lobs = ic_net(nl, c, HS100B_PINS, "LOBS")
        extra = nl.non_cap_members(lobs, exclude=(c,)) if lobs else []
        if extra:
            status = FAIL
            d.append("LOBS also connects %s: it is the return of headphones driven by the codec itself; behind the "
                     "PAM8908 the jack's ground is GND (PAM8908 p.9)" % extra)
        else:
            d.append("LOBS only decoupled (%s)" % [(r, fmt_c(x)) for r, x in nl.cap_list(lobs)])
        d.append("level: 0.995 Vrms into 10 kOhm (p.16); the PAM8908 at 0 dB passes it on: up to 31 mW into 32 Ohm")
    rep.add("A05", title, status, "HS_audio", d)


def check_codec_mic(nl, rep):
    title = "HS-100B microphone: MICIN AC-coupled from the mic contact, VBIAS through resistors, bias current"
    cs = nl.fitted("codec")
    if not cs:
        rep.add("A06", title, SKIP, "HS_audio", ["no HS-100B"])
        return
    status = PASS
    d = []
    for c in cs:
        micin, vbias = ic_net(nl, c, HS100B_PINS, "MICIN"), ic_net(nl, c, HS100B_PINS, "VBIAS")
        if micin is None and vbias is None:
            d.append("%s: MICIN and VBIAS unused (no recording)" % c)
            continue
        if micin is None or vbias is None:
            status = FAIL
            d.append("%s: MICIN -> %s, VBIAS -> %s: an electret needs both" % (c, nl.label(micin), nl.label(vbias)))
            continue
        mem = nl.mems(micin, exclude=c)
        caps = [(r, p) for r, p in mem if nl.kind[r] == "cap" and nl.other_end(r, p)[1] not in (nl.gnd, None)]
        far = {nl.other_end(r, p)[1] for r, p in caps}
        if len(caps) != len(mem) or len(far) != 1:
            status = FAIL
            d.append("MICIN must be fed through one series capacitor (or several in parallel) and nothing else: found %s"
                     % mem)
            continue
        node = far.pop()
        cval = sum(parse_number(nl.value(r), "F") or 0 for r, _ in caps)
        series_r = 0.0
        path = [" + ".join("%s %s" % (r, nl.value(r)) for r, _ in caps)]

        def jack_on(net):
            return [(r, p) for r, p in nl.mems(net) if nl.kind[r] == "jack"]
        if not jack_on(node):
            hop = [(r, o) for r, p, o in nl.two_pin_parts_on(node, ("res",)) if o is not None and jack_on(o)]
            if hop:
                r, node = hop[0]
                series_r = parse_number(nl.value(r), "R") or 0.0
                path.append("%s %s" % (r, nl.value(r)))
        if not jack_on(node):
            status = FAIL
            d.append("MICIN -> %s does not reach a jack contact (through at most one series resistor)" % path)
            continue
        fc = 1 / (2 * math.pi * (series_r + 10e3) * cval)
        d.append("MICIN <- %s <- mic node %s (jack %s): high-pass with the 10 kOhm input (p.6) at %.0f Hz" % (
            " <- ".join(path), node, jack_on(node), fc))
        if fc > 100:
            status = WARN if status == PASS else status
            d.append("above 100 Hz, where the codec's own response starts (p.16): voices get thin")
        if series_r > 3e3:
            status = WARN if status == PASS else status
            d.append("%s in front of a 10 kOhm input: %.1f dB lost" % (fmt_r(series_r), 20 * math.log10(
                (10e3 + series_r) / 10e3)))
        if series_r < 500:
            status = WARN if status == PASS else status
            d.append("no resistor limits the step into MICIN (-0.3..3.96 V, p.15) when a plug goes in")
        z, used = nl.resistance_to_rails(vbias, {node, nl.gnd} | set(nl.power_nets()))
        if z is None or not any(node in {nl.net(r, p) for p in nl.pins_of(r)} for r in used):
            status = FAIL
            d.append("VBIAS does not reach the mic node %s through resistors: the electret gets no bias" % node)
            continue
        filt = [(r, fmt_c(x)) for n in sorted({nl.net(r, p) for r in used for p in nl.pins_of(r)})
                if n not in (vbias, node) for r, x in nl.cap_list(n)]
        d.append("VBIAS (3 V, p.6) -> %s = %s -> mic node, filtered by %s (the HS100B evaluation board: 2.2k + 1.2k with "
                 "4.7 uF)" % (used, fmt_r(z), filt))
        d.append("an electret at 0.3 mA sees %.1f V; with a 3-pole plug, which joins ring 2 and sleeve, VBIAS sources "
                 "%.2f mA" % (3.0 - 0.3e-3 * z, 3.0 / z * 1e3))
        if 3.0 - 0.3e-3 * z < 1.5:
            status = FAIL
            d.append("too little left for an electret capsule (they start working at 1-1.5 V)")
        if not filt:
            status = WARN if status == PASS else status
            d.append("no capacitor filters the bias: its noise goes straight into the microphone signal")
        for n in {nl.net(r, p) for r in used for p in nl.pins_of(r)} - {vbias, node}:
            r1, c1 = parallel(*[v for _, v in nl.resistors_between(vbias, n)]), nl.cap_total(n)
            if r1 and c1:
                corner = 1 / (2 * math.pi * r1 * c1)
                d.append("the bias filter (%s, %s) works above %.0f Hz" % (fmt_r(r1), fmt_c(c1), corner))
                if corner > 50:
                    status = WARN if status == PASS else status
                    d.append("too high to clean the voice band")
        if z < 3.4e3 * 0.95:
            status = WARN if status == PASS else status
            d.append("a lower bias resistance than the evaluation board's 3.4 kOhm")
    rep.add("A06", title, status, "HS_audio", d)


def check_quiet_caps(nl, rep):
    title = ("capacitors of the microphone path and of the codec's references: no piezoelectric (X5R / X7R) ceramic, the "
             "tantalums the right way round and far below their rating")
    cs = nl.fitted("codec")
    if not cs:
        rep.add("A07", title, SKIP, "MICROPHONIC", ["no HS-100B"])
        return
    status = PASS
    d = []
    # DC level of the codec's analog nodes: VBIAS 3 V, VREF and LOBS 1.75 V (p.6)
    level = {}
    for c in cs:
        for nm, v in (("VREF", 1.75), ("LOBS", 1.75), ("VBIAS", 3.0), ("MICIN", 1.75)):
            net = ic_net(nl, c, HS100B_PINS, nm)
            if net:
                level[net] = v
        # the microphone's network: everything the bias reaches through resistors
        todo = [ic_net(nl, c, HS100B_PINS, "VBIAS")]
        while todo:
            n = todo.pop()
            for r, p, o in nl.two_pin_parts_on(n, ("res",)) if n else []:
                if o not in level and o not in nl.power_nets() and o is not None:
                    level[o] = 3.0
                    todo.append(o)
    seen = set()
    for net in sorted(level):
        for r, p in nl.mems(net):
            if nl.kind[r] != "cap" or r in seen:
                continue
            seen.add(r)
            fp, val = nl.parts[r].get("footprint") or "", nl.value(r)
            farad = parse_number(val, "F")
            if "Tantalum" in fp or "CP_" in fp:
                rated = re.search(r"(\d+(?:\.\d+)?)V\b", val)
                plus, minus = nl.net(r, "1"), nl.net(r, "2")
                good = minus == nl.gnd and plus in level and rated and float(rated.group(1)) >= 2 * level[plus]
                d.append("%s %s tantalum: + on %s (%.2f V), - on %s" % (r, val, nl.label(plus), level.get(plus, 0.0),
                                                                     nl.label(minus)))
                if not good:
                    status = FAIL
                    d.append("  pin 1 (the bar) is the positive end: it belongs on the node, pin 2 on GND, with a rating "
                             "of at least twice the voltage")
            elif "C0G" in val or "NP0" in val or (farad is not None and farad <= 1e-9):
                d.append("%s %s: C0G, not piezoelectric" % (r, val))
            else:
                status = WARN if status == PASS else status
                d.append("%s %s on %s: a class 2 ceramic turns the shock of a keystroke into a voltage" % (
                    r, val, nl.label(net)))
    rep.add("A07", title, status, "MICROPHONIC", d)


# ----------------------------------------------- PAM8908 headphone amplifier
def amp_net(nl, a, name):
    return ic_net(nl, a, PAM8908_PINS, name)


def jack_contacts(nl, j):
    """{contact: net} for a PJ-320D-4A, or None if a pin cannot be mapped to the drawing."""
    out = {}
    for p in nl.pins_of(j):
        key = p if p in JACK_CONTACT else (nl.pin_name(j, p) or "").upper()
        key = {"R1": "R1", "R2": "R2", "S": "S", "T": "T"}.get(key, key)
        if key not in JACK_CONTACT:
            return None
        out[JACK_CONTACT[key]] = nl.net(j, p)
    return out


def node_voltages(nl, start, fixed, closed=()):
    """DC voltages of the resistor network around the net `start`: {net: volts}.  The nets in `fixed` are held at their
    voltage, the solder jumpers in `closed` are shorts, the others open.  Pins draw no current."""
    edges, volts, todo = {}, {}, [start]
    while todo:
        n = todo.pop()
        if n in volts:
            continue
        if n not in fixed and nl.net_voltage_nom(n) is not None:
            fixed = {**fixed, n: nl.net_voltage_nom(n)}         # a supply reached on the way holds its voltage
        volts[n] = fixed.get(n, 0.0)
        if n in fixed:
            continue
        for ref, pin, onet in nl.two_pin_parts_on(n, ("res", "jumper")):
            ohm = (0.001 if ref in closed else None) if nl.kind[ref] == "jumper" else parse_number(nl.value(ref), "R")
            if ohm and onet is not None:
                edges[ref] = (n, onet, 1.0 / ohm)
                todo.append(onet)
    for _ in range(2000):
        for n in volts:
            near = [(b if a == n else a, g) for a, b, g in edges.values() if n in (a, b)]
            if n not in fixed and near:
                volts[n] = sum(volts[m] * g for m, g in near) / sum(g for _, g in near)
    return volts


def amp_states(nl, a):
    """The amplifier's control levels: [(jumpers closed, {'EN', 'G0', 'G1': volts}, gain in dB or None)] with its enable
    driven high by the GPIO (at VOH min); plus the driving pad, the series resistor and EN's level with the GPIO low / open."""
    en = amp_net(nl, a, "EN")
    drive = [(r, o) for r, p, o in nl.two_pin_parts_on(en, ("res",))
             if o not in nl.power_nets() and nl.rp_pins_on(o)] if en else []
    if len(drive) != 1:
        return None
    rser, ctl = drive[0]
    ctl_nets = [amp_net(nl, a, n) for n in ("EN", "G0", "G1")]
    jumpers = sorted({r for n in ctl_nets if n for r, _, _ in nl.two_pin_parts_on(n, ("jumper",))})
    states = []
    for closed in [()] + [(j,) for j in jumpers]:
        v = node_voltages(nl, en, {ctl: RP_VOH_MIN, nl.gnd: 0.0}, closed)
        lv = {n: (0.0 if net == nl.gnd else v.get(net)) for n, net in zip(("EN", "G0", "G1"), ctl_nets)}
        bits = tuple(None if lv[n] is None or 0.6 < lv[n] < 1.4 else int(lv[n] >= 1.4) for n in ("G0", "G1"))
        states.append((closed, lv, PAM_GAIN.get(bits)))
    low = node_voltages(nl, en, {ctl: RP_VOL_MAX, nl.gnd: 0.0}).get(en)
    pulls = [parse_number(nl.value(r), "R") for r, p, o in nl.two_pin_parts_on(en, ("res",)) if o == nl.gnd]
    return {"states": states, "series": rser, "control": ctl, "low": low, "pull_down": parallel(*pulls)}


def check_amp_power(nl, rep):
    title = "PAM8908: pinout, PGND / pad / SGND grounding, SGND = jack ground, PVDD 2.5-5.5 V with >= 2.2 uF"
    amps = nl.fitted("hpamp")
    if not amps:
        rep.add("A11", title, SKIP, "PAM_pins", ["no PAM8908"])
        return
    status = PASS
    d = []
    for a in amps:
        mism = nl.name_mismatches(a, PAM8908_PINS)
        if mism:
            status = FAIL
            d += ["%s %s (p.2)" % (a, m) for m in mism]
        pg, sg, vdd = amp_net(nl, a, "PGND"), amp_net(nl, a, "SGND"), amp_net(nl, a, "PVDD")
        eps = {p: nl.net(a, p) for p in nl.extra_pins(a, PAM8908_PINS)}
        d.append("%s: PGND(10) %s | SGND(15) %s | PVDD(14) %s | pad %s" % (
            nl.desc(a), nl.label(pg), nl.label(sg), nl.label(vdd), {p: nl.label(n) for p, n in eps.items()}))
        if pg != nl.gnd:
            status = FAIL
            d.append("PGND must be ground (p.2)")
        if any(n not in (None, pg) for n in eps.values()):
            status = FAIL
            d.append("exposed pad: the same ground as PGND, or floating; never a supply (p.9)")
        jacks = nl.fitted("jack")
        cts = jack_contacts(nl, jacks[0]) if jacks else None
        jg = cts.get("ring2") if cts else None
        if sg is None or sg != nl.gnd or (jacks and jg != sg):
            status = FAIL
            d.append("SGND (%s) must be the net of the headphones' ground contact (%s) (p.9)" % (nl.label(sg), nl.label(jg)))
        else:
            d.append("SGND on the same net as the jack's ground contact (p.9)")
        rail, via = nl.supply_of(vdd)
        if rail is None:
            status = FAIL
            d.append("PVDD not on a known supply rail")
        else:
            d.append("PVDD on %s%s (max %.1f V): inside 2.5-5.5 V, abs max 6 V (p.3)" % (
                nl.labels[rail], " through bead %s" % via if via else "", nl.net_voltage_max(rail)))
        caps = nl.cap_list(vdd)
        big = [r for r, x in caps if x and x >= 2.2e-6 * 0.999]
        d.append("PVDD capacitors %s: 2.2 uF within 5 mm of the pin asked (p.8), distance measured in G01"
                 % [(r, fmt_c(x)) for r, x in caps])
        if not big:
            status = FAIL
            d.append("no capacitor of >= 2.2 uF on PVDD (p.8)")
    rep.add("A11", title, status, "PAM_pins", d)


def check_amp_cp(nl, rep):
    title = "PAM8908 charge pump: about 1 uF between CAP+ and CAP-, HPVDD and HPVSS each to at least as much, nothing else on them"
    amps = nl.fitted("hpamp")
    if not amps:
        rep.add("A12", title, SKIP, "PAM_cp", ["no PAM8908"])
        return
    status = PASS
    d = []
    for a in amps:
        cpp, cpn = amp_net(nl, a, "CAP+"), amp_net(nl, a, "CAP-")
        fly = nl.caps_between(cpp, cpn) if cpp and cpn else []
        d.append("%s: CAP+(11) %s, CAP-(9) %s, flying %s" % (a, nl.label(cpp), nl.label(cpn),
                                                             [(r, fmt_c(x)) for r, x in fly]))
        cf = fly[0][1] if len(fly) == 1 and cpp != cpn else None
        if cf is None or not (1e-6 * 0.999 <= cf <= 2.2e-6 * 1.001):
            status = FAIL
            d.append("exactly one flying capacitor, 1 uF (p.3, p.8) to 2.2 uF (p.2), belongs between CAP+ and CAP-")
        for net, nm in ((cpp, "CAP+"), (cpn, "CAP-")):
            extra = [(r, p) for r, p in nl.mems(net) if r != a and r not in [x for x, _ in fly]] if net else []
            if extra:
                status = FAIL
                d.append("%s also connects %s" % (nm, extra))
        if len({cpp, cpn, amp_net(nl, a, "HPVDD"), amp_net(nl, a, "HPVSS")}) != 4:
            status = FAIL
            d.append("CAP+, CAP-, HPVDD and HPVSS must be four nets")
        for nm, pin in (("HPVDD", 12), ("HPVSS", 8)):
            net = amp_net(nl, a, nm)
            caps = nl.cap_list(net)
            tot = sum(x for _, x in caps if x)
            extra = nl.non_cap_members(net, exclude=(a,)) if net else []
            d.append("%s(%d) %s: %s" % (nm, pin, nl.label(net), [(r, fmt_c(x)) for r, x in caps]))
            if net is None or net in nl.power_nets() or extra or not caps:
                status = FAIL
                d.append("%s is made inside the chip: only its capacitor to GND belongs on it (p.2, p.8) - found %s"
                         % (nm, extra or nl.label(net)))
            elif cf and tot < cf * 0.999:
                status = FAIL
                d.append("%s: %s is less than the flying capacitor's %s (p.8)" % (nm, fmt_c(tot), fmt_c(cf)))
    rep.add("A12", title, status, "PAM_cp", d)


def check_amp_inputs(nl, rep):
    title = "PAM8908 single-ended inputs: INL+/INR+ grounded, INL-/INR- through series capacitors, low-frequency corner"
    amps = nl.fitted("hpamp")
    if not amps:
        rep.add("A13", title, SKIP, "PAM_in", ["no PAM8908"])
        return
    status = PASS
    d = []
    for a in amps:
        st = amp_states(nl, a)
        gains = sorted({g for _, _, g in st["states"] if g is not None}) if st else []
        for plus, minus in (("INL+", "INL-"), ("INR+", "INR-")):
            pn, mn = amp_net(nl, a, plus), amp_net(nl, a, minus)
            if pn != nl.gnd:
                status = FAIL
                d.append("%s on %s: ground for a single-ended source" % (plus, nl.label(pn)))
            mem = nl.mems(mn, exclude=a) if mn else []
            if len(mem) != 1 or nl.kind[mem[0][0]] != "cap" or nl.other_end(*mem[0])[1] in (nl.gnd, None):
                status = FAIL
                d.append("%s must be fed through one series capacitor (p.8: it blocks the source's DC): found %s"
                         % (minus, mem))
                continue
            cref = mem[0][0]
            cval = parse_number(nl.value(cref), "F")
            fcs = {g: 1 / (2 * math.pi * PAM_RIN[g] * cval) for g in gains}
            d.append("%s <- %s %s <- %s ; corner 1/(2 pi RIN C): %s" % (
                minus, cref, nl.value(cref), nl.label(nl.other_end(*mem[0])[1]),
                ", ".join("%.1f Hz at %d dB (RIN %s)" % (fcs[g], g, fmt_r(PAM_RIN[g])) for g in gains)))
            if any(f > 20.0 for f in fcs.values()):
                status = WARN if status == PASS else status
                d.append("  corner above 20 Hz (the datasheet's design example aims at 20 Hz, p.8)")
    rep.add("A13", title, status, "PAM_in", d)


def check_amp_ctl(nl, rep):
    title = ("PAM8908 EN/G0/G1: defined levels (>= 1.4 V or <= 0.6 V), gain per jumper state, off until the firmware runs, "
             "its own GPIO (on after the codec, off before it)")
    amps = nl.fitted("hpamp")
    if not amps:
        rep.add("A14", title, SKIP, "PAM_ctl", ["no PAM8908"])
        return
    status = PASS
    d = []
    for a in amps:
        st = amp_states(nl, a)
        if st is None:
            status = FAIL
            d.append("%s EN on %s: no RP2040 pin drives it through one resistor" % (a, nl.label(amp_net(nl, a, "EN"))))
            continue
        pad = nl.rp_pins_on(st["control"])[0]
        rser = parse_number(nl.value(st["series"]), "R")
        d.append("EN <- %s %s <- %s (RP2040 %s)" % (st["series"], fmt_r(rser), nl.label(st["control"]), rp_label(pad)))
        for closed, lv, gain in st["states"]:
            words = "%s closed" % ", ".join(closed) if closed else "jumpers open"
            txt = ", ".join("%s %s" % (n, "?" if lv[n] is None else "%.2f V" % lv[n]) for n in ("EN", "G0", "G1"))
            if lv["EN"] is None or lv["EN"] < 1.4 or gain is None:
                status = FAIL
                d.append("%s, GPIO high (%.2f V min): %s - EN must be >= 1.4 V, G0 / G1 >= 1.4 V or <= 0.6 V (p.4, p.8)"
                         % (words, RP_VOH_MIN, txt))
            else:
                d.append("%s, GPIO high (%.2f V min): %s -> on, gain %d dB (p.8)" % (words, RP_VOH_MIN, txt, gain))
            if gain is not None and gain > 0:
                status = WARN if status == PASS else status
                d.append("  above 0 dB: the codec's full scale already gives 31 mW into 32 Ohm at 0 dB")
        for name, net in (("EN", amp_net(nl, a, "EN")), ("G0", amp_net(nl, a, "G0")), ("G1", amp_net(nl, a, "G1")),
                          ("the GPIO", st["control"])):
            odd = [(r, p) for r, p in nl.mems(net) if net != nl.gnd and nl.kind[r] not in ("res", "jumper", "hpamp")
                   and r != nl.rp]
            if odd or (net != nl.gnd and nl.net_voltage_nom(net) is not None) or \
                    len(nl.mems(st["control"])) != 2:
                status = FAIL
                d.append("%s on %s: only the control's resistors and the gain jumper belong there, found %s" % (
                    name, nl.label(net), odd or nl.mems(net)))
        if st["low"] is None or st["low"] > 0.6:
            status = FAIL
            d.append("GPIO low: EN %s, above VIL 0.6 V" % st["low"])
        else:
            d.append("GPIO low (%.2f V max): EN %.2f V <= VIL 0.6 V: off" % (RP_VOL_MAX, st["low"]))
        if st["pull_down"] is None:
            status = FAIL
            d.append("no pull-down on EN: it floats while the RP2040 restarts or sits in its boot ROM")
        else:
            d.append("GPIO not driven (reset, boot ROM): EN held low by %s, and by the RP2040's own pull-down (Table 614)"
                     % fmt_r(st["pull_down"]))
        on = {nl.net(s, "3") for s in nl.fitted("loadsw")}
        if st["control"] in on:
            status = FAIL
            d.append("EN shares the load switch's control: the amplifier could not be turned off before the codec (p.9)")
        else:
            d.append("its own GPIO, apart from the sound card's switch: the firmware turns the amplifier on after the codec "
                     "has settled and off before it (p.9); it sees the cable go on the VBUS divider (V02)")
        if not rser or V_VDD / rser > 1e-3:
            status = FAIL
            d.append("too little resistance in series with EN")
        else:
            d.append("EN may not exceed PVDD + 0.3 V (p.3): should the sound card be off with the GPIO high, %s limits the "
                     "current into EN's clamp to %.0f uA" % (st["series"], V_VDD / rser * 1e6))
    rep.add("A14", title, status, "PAM_ctl", d)


# ------------------------------------------------------ TPS22919 load switch
def rail_capacitance(nl, net):
    """Capacitance to GND on `net` plus behind ferrite beads hanging off it (first level)."""
    if net is None:
        return 0.0
    tot = nl.cap_total(net)
    for ref, pin, onet in nl.two_pin_parts_on(net, ("ind",)):
        if onet is not None:
            tot += nl.cap_total(onet)
    return tot


def check_loadsw_power(nl, rep):
    title = "TPS22919: pinout, IN on VBUS (1.6-5.5 V), GND, NC open, 1 uF input capacitor, load and inrush"
    sws = nl.fitted("loadsw")
    if not sws:
        rep.add("S01", title, SKIP, "TPS_pins", ["no TPS22919"])
        return
    status = PASS
    d = []
    for s in sws:
        mism = nl.name_mismatches(s, TPS22919_PINS, {"VOUT": ("OUT",), "NC": ("N/C",)})
        if mism:
            status = FAIL
            d += ["%s %s (p.3)" % (s, m) for m in mism]
        vin, g, nc, vout = nl.net(s, "1"), nl.net(s, "2"), nl.net(s, "4"), nl.net(s, "6")
        d.append("%s: IN(1) %s | GND(2) %s | ON(3) %s | NC(4) %s | QOD(5) %s | VOUT(6) %s" % (
            nl.desc(s), nl.label(vin), nl.label(g), nl.label(nl.net(s, "3")), nl.label(nc), nl.label(nl.net(s, "5")),
            nl.label(vout)))
        if g != nl.gnd:
            status = FAIL
            d.append("GND pin not on ground")
        vmax = nl.net_voltage_max(vin)
        if vin is None or vmax is None:
            status = FAIL
            d.append("IN must be on a supply rail")
        elif vmax > 5.5 + 1e-6:
            status = FAIL
            d.append("IN up to %.1f V > 5.5 V (p.4)" % vmax)
        else:
            d.append("IN on %s (<= %.1f V): inside 1.6-5.5 V, abs max 6 V (p.4)" % (nl.labels[vin], vmax))
        if nc is not None and nl.mems(nc, exclude=s):
            status = FAIL
            d.append("NC connected to %s: p.3 'No connect pin, leave floating'" % nl.label(nc))
        if vout is None or vout == vin or vout in (nl.gnd,):
            status = FAIL
            d.append("VOUT must be a separate switched net")
            continue
        cin = nl.cap_total(vin)
        if cin < 1e-6 * 0.999:
            status = WARN if status == PASS else status
            d.append("input capacitance %s < 1 uF (p.17 10)" % fmt_c(cin))
        else:
            d.append("input capacitance %s >= 1 uF (p.17 10)" % fmt_c(cin))
        cl = rail_capacitance(nl, vout)
        loads = sorted({r for r, p in nl.mems(vout) if nl.kind[r] in ("codec", "hpamp")} |
                       {r for ref, pin, onet in nl.two_pin_parts_on(vout, ("ind",)) for r, p in nl.mems(onet)
                        if nl.kind[r] in ("codec", "hpamp")})
        d.append("load capacitance %s (incl. behind beads); turn-on slew 3.2 mV/us at 5 V (p.5) -> inrush ~%.0f mA; "
                 "loads %s (HS-100B 37 mA typ, PAM8908 4 mA + headphone current) << 1.5 A (p.4)"
                 % (fmt_c(cl), TPS_SR * cl * 1e3, loads))
    rep.add("S01", title, status, "TPS_pins", d)


def check_loadsw_on(nl, rep):
    title = "TPS22919 ON (sound-card enable): an RP2040 GPIO with a pull-down to GND, never floating"
    sws = nl.fitted("loadsw")
    if not sws:
        rep.add("S02", title, SKIP, "TPS_on", ["no TPS22919"])
        return
    status = PASS
    d = []
    for s in sws:
        on = nl.net(s, "3")
        d.append("%s ON(3) -> %s" % (s, nl.label(on)))
        pads = nl.rp_pins_on(on) if on else []
        pulls = nl.resistors_between(on, nl.gnd) if on else []
        others = [(x, p) for x, p in nl.mems(on) if x not in (s, nl.rp) and x not in [r for r, _ in pulls]] if on else []
        if len(pads) != 1 or others:
            status = FAIL
            d.append("ON must be driven by one RP2040 GPIO and nothing else: pads %s, others %s" % (pads, others))
            continue
        d.append("driven by the RP2040's %s: high >= %.2f V > VIH 1 V, abs max 6 V (p.4)" % (rp_label(pads[0]), RP_VOH_MIN))
        if not pulls or not pulls[0][1]:
            status = FAIL
            d.append("no pull-down to GND: the GPIO is high-Z from reset until the firmware runs, and the TPS22919's own "
                     "530 kOhm is disconnected once ON has been high (p.13 Table 1): 'do not leave floating' (p.3)")
            continue
        r, v = pulls[0]
        d.append("pull-down %s %s: ON = %.0f mV with 100 nA leakage (VIL 0.35 V, p.4); %.0f uA from the GPIO when high"
                 % (r, fmt_r(v), v * 100e-9 * 1e3, V_VDD / v * 1e6))
        if v * 100e-9 > 0.35:
            status = FAIL
    rep.add("S02", title, status, "TPS_on", d)


def check_loadsw_qod(nl, rep):
    title = "TPS22919 QOD: tied to VOUT (24 Ohm discharge), through a resistor to VOUT, or open"
    sws = nl.fitted("loadsw")
    if not sws:
        rep.add("S03", title, SKIP, "TPS_qod", ["no TPS22919"])
        return
    status = PASS
    d = []
    for s in sws:
        qod, vout = nl.net(s, "5"), nl.net(s, "6")
        cl = rail_capacitance(nl, vout)
        if qod is None:
            d.append("%s QOD open: no output discharge, VOUT floats when off (Table 2, p.14)" % s)
            continue
        if qod == vout:
            rdis = TPS_RQOD
            d.append("%s QOD tied to VOUT: discharge through the internal %g Ohm (p.3 option 2, p.5)" % (s, TPS_RQOD))
        else:
            rq = nl.resistors_between(qod, vout)
            others = [(r, p) for r, p in nl.mems(qod) if r != s and r not in [x for x, _ in rq]]
            if len(rq) == 1 and rq[0][1] and not others:
                rdis = TPS_RQOD + rq[0][1]
                d.append("%s QOD through %s %s to VOUT: RDIS = %s (p.13 eq.1)" % (s, rq[0][0], fmt_r(rq[0][1]), fmt_r(rdis)))
            else:
                status = FAIL
                d.append("%s QOD on %s (%s): only VOUT, a resistor to VOUT, or open are allowed (p.3)"
                         % (s, nl.label(qod), nl.mems(qod, exclude=s)))
                continue
        tf = 2.2 * rdis * cl
        d.append("tFALL ~ 2.2 x %s x %s = %.2f ms without load (p.13 eq.2); peak discharge current %.0f mA" % (
            fmt_r(rdis), fmt_c(cl), tf * 1e3, V_VBUS_MAX / rdis * 1e3))
    rep.add("S03", title, status, "TPS_qod", d)


# -------------------------------------------------------------- headset jack
def check_jack(nl, rep):
    title = ("PJ-320D-4A contacts (from the drawing) wired as a CTIA headset jack: tip = left, ring 1 = right, "
             "ring 2 = ground, sleeve = microphone; an ESD clamp on each")
    jacks = nl.fitted("jack")
    amps, codecs = nl.fitted("hpamp"), nl.fitted("codec")
    if not jacks or not amps or not codecs:
        rep.add("J01", title, SKIP, "JACK", ["no 3.5 mm jack with a codec and an amplifier"])
        return
    status = PASS
    d = []
    for j in jacks:
        cts = jack_contacts(nl, j)
        if cts is None or set(cts) != {"tip", "ring1", "ring2", "sleeve"}:
            status = FAIL
            d.append("%s pins %s cannot be mapped to the drawing's 1-4 / S-T-R1-R2" % (j, nl.pins_of(j)))
            continue
        d.append("%s: %s" % (nl.desc(j), ", ".join("%s(%s) -> %s" % (k, JACK_CTIA[k], nl.label(v))
                                                       for k, v in sorted(cts.items()))))

        def outputs(net):
            """The amplifier outputs reached from `net` through the output ferrite."""
            hits = []
            for n, via in nl.through_series(net, kinds=("ind",), depth=1, no_enter=set(nl.power_nets())).items():
                hits += [(PAM8908_PINS.get(p), via) for r, p in nl.mems(n)
                         if r in amps and PAM8908_PINS.get(p) in ("OUTL", "OUTR")]
            return hits
        for contact, want in (("tip", "OUTL"), ("ring1", "OUTR")):
            near = set(nl.through_series(cts[contact], kinds=("ind",), depth=1)) if cts[contact] else set()
            odd = [(r, p) for n in near for r, p in nl.mems(n) if nl.kind[r] not in ("jack", "ind", "clamp", "cap", "hpamp")]
            if odd or any(n == nl.gnd or nl.supply_of(n)[0] for n in near):
                status = FAIL
                d.append("%s: the headphone line also meets %s" % (contact, odd or [nl.label(n) for n in near]))
            hits = outputs(cts[contact])
            if [h[0] for h in hits] != [want]:
                status = FAIL
                d.append("%s (%s) reaches %s, expected the amplifier's %s (%s)" % (contact, nl.label(cts[contact]), hits,
                                                                                want, JACK_CTIA[contact]))
            else:
                d.append("%s <- %s %s via %s" % (contact, amps[0], want, hits[0][1] or "nothing"))
        if cts["ring2"] != nl.gnd:
            status = FAIL
            d.append("ring 2 must be ground in a CTIA jack (found %s)%s" % (
                nl.label(cts["ring2"]), " - sleeve on GND = OMTP wiring" if cts["sleeve"] == nl.gnd else ""))
        else:
            d.append("ring 2 on GND (= the amplifier's SGND net, checked in A11)")
        mic = cts["sleeve"]
        micin = ic_net(nl, codecs[0], HS100B_PINS, "MICIN")
        way = nl.through_series(mic, kinds=("res", "cap"), depth=2, no_enter=set(nl.power_nets())).get(micin)
        if mic in nl.power_nets() or not way or outputs(mic):
            status = FAIL
            d.append("sleeve on %s: in a CTIA headset it is the microphone and must reach MICIN" % nl.label(mic))
        else:
            d.append("sleeve -> %s -> MICIN (bias and coupling checked in A06)" % way)
        for contact in ("tip", "ring1", "sleeve"):
            clamps = [r for r, p, o in nl.two_pin_parts_on(cts[contact], ("clamp",)) if o == nl.gnd]
            if clamps:
                d.append("%s: ESD clamp %s to GND, bidirectional (the amplifier's outputs swing below GND)"
                         % (contact, clamps))
            else:
                status = WARN if status == PASS else status
                d.append("%s: no ESD clamp at the jack" % contact)
        d.append("rating 0.5 A / 30 V DC (drawing): far above headphone currents")
    rep.add("J01", title, status, "JACK", d)


# ------------------------------------------------- VBUS protection and sense
TVS_VBR_MIN, TVS_VC, TVS_IR_MAX = 6.4, 9.2, 200e-6   # SMF5.0A (C2857263)
USB_ATTACH_C_MAX = 10e-6                             # USB 2.0 7.2.4.1
CABLE_L = 1e-6                                       # ~1 m USB cable
X5R_5V_DERATE = 0.6                                  # 0603/0805 X5R at 5 V DC bias (typical, Samsung CL series curves)


def check_vbus_protection(nl, rep):
    title = ("VBUS at the receptacle: TVS surge clamp, damped bulk capacitor (hot-plug ringing), total capacitance "
             "within USB's 10 uF; the parts on VBUS with the lowest rating")
    vbus, gnd = nl.vbus, nl.gnd
    if not vbus or not nl.first("usbc"):
        rep.add("V01", title, SKIP, "VBUS_prot", ["no USB receptacle / VBUS"])
        return
    status, d = PASS, []
    tvs = [r for r in nl.fitted("tvs") if {nl.net(r, p) for p in nl.pins_of(r)} == {vbus, gnd}]
    if not tvs:
        status = WARN
        d.append("no TVS from VBUS to GND: surges and hot-plug ringing only meet the USBLC6's ESD clamp (VBR >= 6 V)")
    for r in tvs:
        a, k, _ = nl.diode_ak(r)
        if nl.net(r, k) == vbus and nl.net(r, a) == gnd:
            d.append("%s %s: cathode on VBUS, anode on GND; VBR >= %.1f V above USB-C's 5.5 V (off in use, leakage <= "
                     "%.0f uA at 5 V), clamps <= %.1f V at its rated surge" % (r, nl.value(r), TVS_VBR_MIN,
                                                                               TVS_IR_MAX * 1e6, TVS_VC))
        else:
            status = FAIL
            d.append("%s is reversed (cathode must be on VBUS): it would conduct at 0.7 V" % r)
    ceramic = [(r, c) for r, c in nl.cap_list(vbus) if c]
    c_direct = sum(c for _, c in ceramic)
    damp = []
    for r, pin, onet in nl.two_pin_parts_on(vbus, ("res",)):
        others = [m for m in nl.mems(onet) if m[0] != r]
        if others and all(nl.kind[m[0]] == "cap" and nl.other_end(*m)[1] == gnd for m in others):
            damp.append((r, parse_number(nl.value(r), "R"), onet, sum(parse_number(nl.value(m[0]), "F") or 0
                                                                     for m in others)))
    d.append("ceramic directly on VBUS: %s = %s (about %s at 5 V)" % ([x for x, _ in ceramic], fmt_c(c_direct),
                                                                    fmt_c(c_direct * X5R_5V_DERATE)))
    if not damp:
        status = WARN if status == PASS else status
        d.append("no damped bulk capacitor: a ~1 uH cable into the ceramic alone rings on hot-plug (overshoot up to ~2x)")
    for r, R, net, C in damp:
        z0 = math.sqrt(CABLE_L / (c_direct * X5R_5V_DERATE))
        n = C / c_direct
        ok = R is not None and 0.3 * z0 <= R <= 3 * z0 and n >= 2
        d.append("damping: %s %s in series with %s on %s; Z0 of 1 uH into %s = %.2f Ohm, Cd / C = %.1f (>= 2 needed, "
                 "R near Z0)" % (r, fmt_r(R), fmt_c(C), net, fmt_c(c_direct * X5R_5V_DERATE), z0, n))
        if not ok:
            status = WARN if status == PASS else status
            d.append("the RC branch is outside the useful damping range")
    total = c_direct + sum(C for *_, C in damp)
    d.append("total capacitance on VBUS at attach: %s (USB 2.0 7.2.4.1: <= 10 uF; capacitance behind the 3.3 V "
             "regulator and the soft-started load switch not counted)" % fmt_c(total))
    if total > USB_ATTACH_C_MAX * 1.001:
        status = WARN if status == PASS else status
        d.append("above 10 uF: the attach inrush exceeds USB 2.0 7.2.4.1")
    six = [r for r, p in nl.mems(vbus) if nl.kind[r] in ("loadsw", "hub")]
    for r in six:
        d.append("%s on VBUS: abs max %s: the TVS and the damping are there for the peak of a hot plug, which lasts "
                 "microseconds" % (nl.desc(r), "6 V" if nl.kind[r] == "loadsw" else "5.5 V"))
    if any(nl.kind[r] == "hub" for r in six):
        status = WARN if status == PASS else status
        d.append("the hub's V5 (abs max 5.5 V) on VBUS: CH334 6.4 recommends the on-board 3.3 V")
    rep.add("V01", title, status, "VBUS_prot", d)


def check_vbus_sense(nl, rep):
    title = "VBUS sense for the firmware: a divider into an ADC GPIO, inside the ADC range up to USB-C's 5.5 V"
    if not nl.rp or not nl.vbus:
        rep.add("V02", title, SKIP, "VBUS_sense", ["no RP2040"])
        return
    adc = {38: "GPIO26/ADC0", 39: "GPIO27/ADC1", 40: "GPIO28/ADC2", 41: "GPIO29/ADC3"}
    found = []
    for r, pin, onet in nl.two_pin_parts_on(nl.vbus, ("res",)):
        pads = [int(p) for x, p in nl.mems(onet) if x == nl.rp]
        if not pads:
            continue
        found.append((r, onet, pads, nl.resistors_between(onet, nl.gnd), nl.cap_list(onet)))
    if not found:
        rep.add("V02", title, SKIP, "VBUS_sense", ["no divider from VBUS to an RP2040 pin"])
        return
    status, d = PASS, []
    for r, net, pads, bottom, caps in found:
        rt = parse_number(nl.value(r), "R")
        rb = parallel(*[v for _, v in bottom if v]) if bottom else None
        d.append("%s %s from VBUS to %s, RP2040 pin(s) %s" % (r, fmt_r(rt), net, ["%d %s" % (p, adc.get(p, "not ADC"))
                                                                               for p in pads]))
        if any(p not in adc for p in pads):
            status = FAIL
            d.append("not an ADC pin: the firmware cannot read the level")
        if not rb:
            status = FAIL
            d.append("no resistor to GND: the pin would see VBUS through %s" % r)
            continue
        k = rb / (rt + rb)
        d.append("ratio %.3f: 5.0 V -> %.2f V, 5.5 V -> %.2f V (ADC range 0-3.3 V), 4.4 V -> %.2f V" %
                 (k, 5.0 * k, 5.5 * k, 4.4 * k))
        if 5.5 * k > V_VDD:
            status = FAIL
            d.append("above IOVDD at 5.5 V")
        elif 5.5 * k < 2.0:
            status = WARN if status == PASS else status
            d.append("little of the ADC's range is used")
        odd = [(x, p) for x, p in nl.mems(net) if x != nl.rp and x not in [b for b, _ in bottom] + [r]
               and x not in [q for q, _ in caps]]
        if odd or len(pads) != 1:
            status = FAIL
            d.append("only the divider and its capacitor belong on this net: found %s, pads %s" % (odd, pads))
        th = rt * rb / (rt + rb)
        c = sum(x for _, x in caps if x)
        d.append("source %s, %s at the pin: tau %.0f us; divider current %.0f uA at 5 V" %
                 (fmt_r(th), fmt_c(c) if c else "no capacitor", th * c * 1e6, 5.0 / (rt + rb) * 1e6))
        if c and th * c > 100e-6:
            status = WARN if status == PASS else status
            d.append("slow: an unplug (VBUS falling ~4 mV/us) is seen late")
    rep.add("V02", title, status, "VBUS_sense", d)


# -------------------------------------------------------------------- layout
LAYOUT_LIMITS = {  # kind: (mm of copper, vias, status when over, capacitance the far end must have, in farad)
    "decoupling": (5.0, 0, FAIL, (47e-9, 470e-9)), "decoupling_shared": (8.0, 0, FAIL, (47e-9, 2.2e-6)),
    "regulator": (2.5, 0, FAIL, (0.9e-6, 10e-6)), "supply": (5.0, 0, FAIL, (0.9e-6, 22e-6)),
    "codec_ref": (6.0, 0, FAIL, (90e-9, 22e-6)), "charge_pump": (5.0, 0, FAIL, (0.9e-6, 4.7e-6)),
    "crystal": (8.0, 0, FAIL, None), "crystal_load": (3.0, 0, FAIL, (4e-12, 40e-12)),
    "usb_hs": (25.0, 0, FAIL, None), "usb_fs": (150.0, 0, WARN, None), "usb_termination": (6.0, 0, FAIL, None),
    "jack_esd": (6.0, 0, WARN, None), "vbus_clamp": (6.0, 0, WARN, None),
}
LAYOUT_SKEW = {"usb_hs": 3.8, "usb_fs": 5.0}         # mm between D+ and D- of one pair


def check_layout(nl, rep):
    title = ("layout, measured on the routed PCB: supply pins to their capacitors, crystal, USB pairs and termination, "
             "codec and amplifier supplies, jack and VBUS clamps (copper path length, vias, skew)")
    lay = nl.data.get("layout")
    if not lay:
        rep.add("G01", title, SKIP, "layout", ["no measurements in this netlist (pcb/verify_netlist.py adds them from "
                                               "the routed board)"])
        return
    status, d = PASS, []
    pairs = defaultdict(list)
    for m in lay:
        limit, vias, bad, farad = LAYOUT_LIMITS[m["kind"]]
        far = m["to"].split(".")[0]
        got = parse_number(nl.value(far), "F") if far in nl.parts and nl.kind[far] == "cap" else None
        if far not in nl.parts or nl.dnp(far) or farad and not (got and farad[0] <= got <= farad[1]):
            status = FAIL
            d.append("%-17s %-9s %s: %s is not the capacitor expected there (%s)" % (
                m["kind"], m["net"], m["from"], far, "%s to %s" % tuple(map(fmt_c, farad)) if farad else "a part"))
        if m["mm"] is None:
            status = FAIL
            d.append("%-17s %-9s %s -> %s: not joined by tracks" % (m["kind"], m["net"], m["from"], m["to"]))
            continue
        over = m["mm"] > limit or m["vias"] > vias
        d.append("%-17s %-9s %s -> %s: %6.2f mm, %d via(s)%s" % (
            m["kind"], m["net"], m["from"], m["to"], m["mm"], m["vias"],
            "  OVER (<= %g mm, %d vias)" % (limit, vias) if over else ""))
        if over:
            status = FAIL if bad == FAIL or status == FAIL else WARN
        if m["net"][-3:] in ("_DP", "_DN") and m["kind"] in LAYOUT_SKEW:
            pairs[(m["kind"], m["net"][:-3])].append(m["mm"])
    for (kind, name), mm in sorted(pairs.items()):
        skew = max(mm) - min(mm)
        d.append("%-17s %-9s pair: D+ and D- differ by %.2f mm (<= %g mm)" % (kind, name, skew, LAYOUT_SKEW[kind]))
        if len(mm) != 2 or skew > LAYOUT_SKEW[kind]:
            status = FAIL
    d.append("limits: %s" % ", ".join("%s <= %g mm" % (k, v[0]) for k, v in LAYOUT_LIMITS.items()) + "; no vias anywhere")
    rep.add("G01", title, status, "layout", d)


# ------------------------------------------------- LED, buttons, test points
def check_leds(nl, rep):
    leds = nl.fitted("led")
    if not leds:
        rep.add("D01", "LEDs", SKIP, "LED_red", [])
        return
    status = PASS
    d = []

    def resolve(net, exclude):
        """What drives a LED's end, through at most one series resistor: (kind, net, ohm)."""
        if net is None:
            return ("open", None, None)
        if net in nl.power_nets():
            return ("gnd" if net == nl.gnd else "supply", net, None)
        if any(p in RP_GPIO for p in nl.rp_pins_on(net)):
            return ("gpio", net, None)
        rs = nl.two_pin_parts_on(net, ("res",), exclude=exclude)
        if len(rs) == 1:
            ref, pin, onet = rs[0]
            k, far, _ = resolve(onet, ref)
            return (k, far, parse_number(nl.value(ref), "R"))
        return ("other", net, None)

    for l in leds:
        a, k, assumed = nl.diode_ak(l)
        vf, vfmin, ifmax, src, generic = led_params(nl.parts[l])
        an, kn = nl.net(l, a), nl.net(l, k)
        (ka, fa, ra), (kk, fk, rk) = resolve(an, l), resolve(kn, l)
        d.append("%s: anode(%s) %s -> [%s%s] ; cathode(%s) %s -> [%s%s]%s" % (
            nl.desc(l), a, nl.label(an), ka, " via %s" % fmt_r(ra) if ra else "",
            k, nl.label(kn), kk, " via %s" % fmt_r(rk) if rk else "",
            " [polarity assumed: pin 1 = cathode]" if assumed else ""))
        r = ra or rk
        if (ka, kk) not in (("gpio", "gnd"), ("supply", "gpio"), ("supply", "gnd")) or r is None:
            status = FAIL
            d.append("  current must flow from a GPIO or a supply through one resistor to GND or a GPIO")
            continue
        odd = [(x, p) for n in {an, kn, fa, fk} - set(nl.power_nets()) for x, p in nl.mems(n)
               if x not in (l, nl.rp) and nl.kind[x] != "res"]
        if odd or sum(len(nl.mems(n)) for n in {an, kn, fa, fk} - set(nl.power_nets())) != 4:
            status = FAIL
            d.append("  its nets carry more than the GPIO, the resistor and the LED: %s" % odd)
        i = ((nl.net_voltage_nom(fa) if ka == "supply" else V_VDD) - vf) / r * 1000
        d.append("  I ~ %.1f mA (Vf %.2f V%s, %s) ; LED IF max %.0f mA" % (i, vf, ", assumed" if generic else "", fmt_r(r),
                                                                         ifmax))
        if i > ifmax:
            status = FAIL
            d.append("  exceeds the LED maximum forward current")
        elif i < 0.3:
            status = WARN if status == PASS else status
            d.append("  hardly visible")
        if "gpio" in (ka, kk):
            # RP2040 drive strength 2/4/8/12 mA, default 4 mA; VOH >= 2.62 V at the selected current (Tables 614, 625)
            if i > 4.0:
                status = FAIL if i > 12.0 else (WARN if status == PASS else status)
                d.append("  above the default 4 mA drive (Table 614)")
            else:
                d.append("  within the default 4 mA drive (VOH >= 2.62 V at 4 mA, Table 625)")
            pad = nl.rp_pins_on(fa if ka == "gpio" else fk)[0]
            d.append("  active-%s, on the RP2040's %s" % ("high" if ka == "gpio" else "low", rp_label(pad)))
            if ka == "supply" and (nl.net_voltage_max(fa) or V_VDD) - vfmin > V_VDD + 0.3:
                status = WARN if status == PASS else status
                d.append("  with the pin high-Z the LED pulls it above its maximum")
    meta_led = (nl.data.get("matrix") or {}).get("status_led")
    if nl.rp and meta_led:
        # the firmware drives the pin named in the metadata: it must be the one with the LED on it
        pad = rp_pin_by_name(meta_led)
        net = nl.rppin(pad) if pad else None
        near = {net} | {o for _, _, o in nl.two_pin_parts_on(net, ("res",))} if net else set()
        hit = sorted(l for l in leds if near & {nl.net(l, p) for p in nl.pins_of(l)})
        if hit:
            d.append("matrix.status_led %s = pad %d %s: drives %s" % (meta_led, pad, RP_PINS[pad], hit))
        else:
            status = FAIL
            d.append("matrix.status_led %s (pad %s) has no LED on it: the firmware would drive the wrong pin"
                     % (meta_led, pad))
    rep.add("D01", "LEDs: polarity, series resistor, current within LED / driver limits", status,
            SRC["LED_red"] + "; " + SRC["RP_io"], d)


def check_buttons(nl, rep):
    title = "RESET (RUN) and BOOT (QSPI_SS strap) push buttons: signal and GND on two pads that only the contact can join"
    run = nl.rppin(RP_RUN)
    sig = {}
    for t in nl.fitted("tact"):
        nets = {nl.net(t, p) for p in nl.pins_of(t)}
        if run is not None and run in nets:
            sig[t] = (run, "RESET: RUN")
        for ref, rb, bnet in rp_boot_paths(nl):
            if bnet in nets:
                sig[t] = (bnet, "BOOT: QSPI_SS through %s %s" % (ref, fmt_r(rb)))
    if not nl.fitted("tact"):
        rep.add("R01", title, SKIP, "TACT", ["no tactile switch"])
        return
    status = PASS
    d = []
    for t in nl.fitted("tact"):
        if t not in sig:
            status = FAIL
            d.append("%s does nothing: neither on RUN nor on the QSPI_SS strap" % nl.desc(t))
    for t, (net, what) in sorted(sig.items()):
        used = {p: nl.net(t, p) for p in nl.pins_of(t) if nl.net(t, p) is not None}
        d.append("%s (%s): %s" % (nl.desc(t), what, {p: nl.label(n) for p, n in used.items()}))
        diagonal = next((v for k, v in TACT_DIAGONALS.items() if k in (nl.parts[t].get("footprint") or "")), None)
        if len(used) != 2 or set(used.values()) != {net, nl.gnd}:
            status = FAIL
            d.append("exactly two pads must be used: %s and GND" % nl.label(net))
        elif diagonal is None:
            status = WARN if status == PASS else status
            d.append("footprint not known here: measure on the bare board that pads %s are open when not pressed"
                     % sorted(used))
        elif frozenset(used) not in diagonal:
            status = FAIL
            d.append("pads %s are neighbours and may be one terminal inside the switch: use two diagonal ones" % sorted(used))
        else:
            d.append("pads %s are diagonal: whichever pair of neighbours is one terminal inside, only the contact joins "
                     "these two" % sorted(used))
    d.append("contact rating 50 mA / 12 V: fine for logic-level straps; no debouncing needed (reset / boot strap)")
    rep.add("R01", title, status, "TACT", d)


def check_testpoints(nl, rep):
    tps = nl.refs("tp")
    if not tps:
        rep.add("T01", "test points", SKIP, "NETLIST", ["no test points"])
        return
    status = PASS
    d = []
    role = {"SWDIO": nl.rppin(RP_SWDIO), "SWCLK": nl.rppin(RP_SWCLK), "RUN": nl.rppin(RP_RUN), "GND": nl.gnd,
            "3V3": nl.vdd, "VBUS": nl.vbus}
    for t in tps:
        want = role.get(nl.value(t).upper())
        if nl.value(t).upper() not in role:
            status = WARN if status == PASS else status
            d.append("%s: a name this script does not know, its net is not verified" % nl.desc(t))
        elif want is None or {nl.net(t, p) for p in nl.pins_of(t)} != {want}:
            status = FAIL
            d.append("%s is not on the net its name promises (%s)" % (nl.desc(t), nl.label(want)))
        for p in nl.pins_of(t):
            net = nl.net(t, p)
            if net is None or len(nl.mems(net)) < 2:
                status = FAIL
                d.append("%s on %s is floating" % (nl.desc(t), nl.label(net)))
            else:
                d.append("%s -> %s" % (nl.desc(t), nl.label(net)))
    rep.add("T01", "test points sit on the nets their names promise", status, "NETLIST", d)


# ------------------------------------------------------- key matrix, pin map
def matrix_meta_pins(nl, key):
    """Ordered RP2040 pad numbers from the matrix metadata (rows / cols) or None."""
    lst = (nl.data.get("matrix") or {}).get(key)
    return [rp_pin_by_name(name) for name in lst] if lst else None


def check_matrix(nl, rep):
    keys = nl.fitted("key")
    t1 = "key matrix cells: pin 1 on a column, pin 2 on a private net with one diode anode, cathode on a row"
    t2 = "row / column nets pure (one RP2040 pin each), no duplicate cell, the pin map of the firmware agrees"
    if not keys or not nl.rp:
        rep.add("K01", t1, SKIP if not keys else FAIL, "D4148", ["no key switches" if not keys else "no RP2040"])
        return
    s1, d1 = PASS, []
    gpio_net = nl.rp_gpio_nets()
    cells = []       # (key, column net, row net)
    for ref in keys:
        label = "key %s '%s'" % (ref, nl.value(ref))
        cn, sn = nl.net(ref, "1"), nl.net(ref, "2")
        mem = nl.mems(sn, exclude=ref) if sn else []
        if sorted(nl.pins_of(ref)) != ["1", "2"] or cn not in gpio_net or sn in gpio_net:
            s1 = FAIL
            d1.append("%s: expected pin 1 on a column and pin 2 on a net of its own, got %s / %s" % (
                label, nl.label(cn), nl.label(sn)))
            continue
        if len(mem) != 1 or nl.kind[mem[0][0]] != "mdiode":
            s1 = FAIL
            d1.append("%s: net %s must hold exactly one diode, has %s" % (label, sn, mem))
            continue
        dref, dpin = mem[0]
        a, k, assumed = nl.diode_ak(dref)
        if (a, k) != ("2", "1") or dpin != a:
            s1 = FAIL
            d1.append("%s: diode %s: the anode (pin 2) goes to the switch, the cathode (pin 1) to the row" % (label, dref))
            continue
        rn = nl.net(dref, k)
        if rn not in gpio_net or rn == cn:
            s1 = FAIL
            d1.append("%s: the cathode of %s is on %s, not on a row" % (label, dref, nl.label(rn)))
            continue
        cells.append((ref, cn, rn))
    d1.insert(0, "%d of %d keys well formed: column -> switch -> 1N4148W -> row; 75 V / 150 mA far above matrix levels"
              % (len(cells), len(keys)))
    rep.add("K01", t1, s1, "D4148", d1)

    s2, d2 = PASS, []
    col_nets, row_nets = {c for _, c, _ in cells}, {r for _, _, r in cells}
    for nets, what, kind in ((col_nets, "column", "key"), (row_nets, "row", "mdiode")):
        for n in sorted(nets):
            bad = [(r, p) for r, p in nl.mems(n) if nl.kind[r] != kind and r != nl.rp]
            if bad or len(nl.rp_pins_on(n)) != 1:
                s2 = FAIL
                d2.append("%s net %s: foreign members %s, RP2040 pads %s" % (what, n, bad, nl.rp_pins_on(n)))
    if col_nets & row_nets:
        s2 = FAIL
        d2.append("nets used both as row and column: %s" % (col_nets & row_nets))
    rows, cols = matrix_meta_pins(nl, "rows"), matrix_meta_pins(nl, "cols")
    for found, meta, what in ((row_nets, rows, "rows"), (col_nets, cols, "cols")):
        pads = sorted(gpio_net[n] for n in found)
        if not meta or None in meta or sorted(meta) != pads:
            s2 = FAIL
            d2.append("matrix.%s %s does not match the pads found %s" % (what, nl.data.get("matrix", {}).get(what),
                                                                         [rp_label(p) for p in pads]))
    coords = defaultdict(list)
    for ref, cn, rn in cells if s2 == PASS else []:
        rc = (rows.index(gpio_net[rn]), cols.index(gpio_net[cn]))
        coords[rc].append(ref)
        m = re.search(r"\((\d+)\s*,\s*(\d+)\)", nl.parts[ref].get("note") or "")
        if not m or (int(m.group(1)), int(m.group(2))) != rc:
            s2 = FAIL
            d2.append("%s: its place in the layout %s is not its place in the matrix %s" % (ref, m and m.group(0), rc))
    dups = {rc: refs for rc, refs in coords.items() if len(refs) > 1}
    if dups:
        s2 = FAIL
        d2.append("two switches on the same (row, col): %s" % dups)
    d2.insert(0, "%d rows x %d columns, %d cells occupied, rows %s, cols %s" % (
        len(row_nets), len(col_nets), len(coords), nl.data.get("matrix", {}).get("rows"),
        nl.data.get("matrix", {}).get("cols")))
    rep.add("K02", t2, s2, "D4148", d2)


def check_sound_pins(nl, rep):
    title = "the sound card's three RP2040 pins are the ones the firmware uses (load switch, amplifier, VBUS sense)"
    want = nl.data.get("matrix", {}).get("sound")
    amps = nl.fitted("hpamp")
    if not want or not nl.rp or not amps:
        rep.add("K03", title, SKIP, "NETLIST", ["no pin map of the sound card in this netlist"])
        return
    st = amp_states(nl, amps[0])
    nets = {"enable": {nl.net(s, "3") for s in nl.fitted("loadsw")},
            "amplifier": {st["control"]} if st else set(),
            "vbus_sense": {o for _, _, o in nl.two_pin_parts_on(nl.vbus, ("res",))
                           if o not in nl.power_nets() and nl.rp_pins_on(o)}}
    status, d = PASS, []
    for what, pin in sorted(want.items()):
        pad = rp_pin_by_name(pin)
        ok = pad is not None and nets.get(what) == {nl.rppin(pad)}
        d.append("%s: %s = pad %s on %s%s" % (what, pin, pad, nl.label(nl.rppin(pad)) if pad else "?",
                                             "" if ok else " - expected %s" % sorted(map(str, nets.get(what, ())))))
        if not ok:
            status = FAIL
    rep.add("K03", title, status, "NETLIST", d)


# ----------------------------------------------------------------------------
def run(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    nl = Netlist(data)
    rep = Report()
    title = "%s, %s" % (data.get("design", "?"), path)
    checks = [
        ("N00", check_consistency), ("N01", check_floating),
        ("Q01", check_rp_pins), ("Q02", check_rp_gnd), ("Q03", check_rp_supply), ("Q04", check_rp_decoupling),
        ("Q05", check_rp_core), ("Q06", check_rp_crystal), ("Q07", check_rp_flash), ("Q08", check_rp_bootsel),
        ("Q09", check_rp_run), ("Q10", check_rp_swd), ("Q11", check_rp_usb), ("Q12", check_rp_budget),
        ("Q13", check_rp_gpio_nets), ("Q14", check_rp_gpio_overvoltage),
        ("L01-L03", check_ldo), ("P01", check_power_nets_distinct),
        ("U01", check_usbc), ("U02", check_esd), ("U03", check_usb_topology),
        ("H01", check_hub_power), ("H02", check_hub_crystal), ("H03", check_hub_cfg),
        ("A01", check_codec_supply), ("A02", check_codec_regs), ("A03", check_codec_cfg), ("A04", check_codec_usb),
        ("A05", check_codec_lineout), ("A06", check_codec_mic), ("A07", check_quiet_caps),
        ("A11", check_amp_power), ("A12", check_amp_cp), ("A13", check_amp_inputs), ("A14", check_amp_ctl),
        ("S01", check_loadsw_power), ("S02", check_loadsw_on), ("S03", check_loadsw_qod), ("J01", check_jack),
        ("V01", check_vbus_protection), ("V02", check_vbus_sense), ("G01", check_layout),
        ("D01", check_leds), ("R01", check_buttons), ("T01", check_testpoints),
        ("K01-K02", check_matrix), ("K03", check_sound_pins),
    ]
    for code, fn in checks:
        try:
            fn(nl, rep)
        except Exception as exc:  # a crashing check must never hide a problem: report it as FAIL
            rep.add(code, "%s (check crashed)" % fn.__name__, FAIL, "NETLIST",
                    ["internal error while checking: %s: %s" % (type(exc).__name__, exc)])
    return rep.print(title)


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    ok = True
    for path in argv[1:]:
        ok = run(path) and ok
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))

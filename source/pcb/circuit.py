"""The circuit of Lira as data: every part with its pins and the net each pin is on.

This is the single description of the connectivity. From it come:
  * the nets of the PCB (pcb/gen_pcb.py and pcb/electronics.py place these parts, pcb/route_*.py draw their tracks),
  * the schematic (pcb/gen_schematic.py),
  * the JSON netlist read by the independent checks (pcb/check_circuit.py),
  * the consistency check PCB == schematic == this file (pcb/verify_netlist.py).

A wired keyboard with a sound card on one USB-C cable:
  * a WCH CH334P USB 2.0 hub behind the receptacle, with two of its ports used;
  * a Raspberry Pi RP2040 with the minimum circuit of Raspberry Pi's "Hardware design with RP2040" (the Pico's circuit):
    12 MHz crystal, W25Q128 QSPI flash, 27 ohm on USB D+ / D-, BOOT and RESET buttons;
  * a C-Media HS-100B USB audio codec and a PAM8908 headphone amplifier on a 3.5 mm headset jack (headphones and
    microphone). The RP2040 switches the sound card's 5 V and, separately, the amplifier, and watches VBUS so that the
    amplifier is off before the supplies fall when the cable is pulled.
NOTES and AUDIO_NOTES give the reasons behind the choices; they are printed on the schematic.
"""

# --------------------------------------------------------------------------------------------- Raspberry Pi RP2040
# Pad number -> pin name (RP2040 datasheet 1.4.1, QFN-56; == KiCad's MCU_RaspberryPi:RP2040 symbol).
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
# Pads with a fixed role (net name). The 1.1 V core supply: the internal regulator's output (VREG_VOUT) feeds both
# DVDD pins. TESTEN is grounded (datasheet: "connect to ground"). USB through 27 ohm to the hub's port 3. The sound
# card's 5 V (GPIO0) and the headphone amplifier (GPIO1) leave at the back of the right side, above the matrix lines; the
# firmware watches VBUS on GPIO29 (ADC3) through a divider.
RP_FIXED = {
    1: "3V3", 10: "3V3", 22: "3V3", 33: "3V3", 42: "3V3", 49: "3V3", 43: "3V3", 44: "3V3", 48: "3V3",
    23: "1V1", 45: "1V1", 50: "1V1", 19: "GND", 57: "GND", 20: "XIN", 21: "XOUT", 24: "SWCLK", 25: "SWDIO",
    26: "RESET", 46: "RP_DN", 47: "RP_DP", 51: "QSPI_SD3", 52: "QSPI_SCLK", 53: "QSPI_SD0", 54: "QSPI_SD2",
    55: "QSPI_SD1", 56: "QSPI_SS", 2: "AUD_EN", 3: "AMP_ON", 41: "VBUS_SENSE",
}
# The key matrix and the status LED, in the order in which their tracks leave the package without crossing
# (pcb/route_mcu.py): rows and columns 0-5 from the left side, column 6 from the front, columns 7-16 from the right side.
ROW_PADS = (32, 31, 30, 29)
COL_PADS = (39, 38, 37, 36, 35, 34, 27, 14, 13, 12, 11, 9, 8, 7, 6, 5, 4)
LED_PAD = 40
RP_NETS = {**RP_FIXED, **{p: "ROW%d" % i for i, p in enumerate(ROW_PADS)},
           **{p: "COL%d" % i for i, p in enumerate(COL_PADS)}, LED_PAD: "LED_RED"}
assert len(RP_NETS) == len(RP_FIXED) + len(ROW_PADS) + len(COL_PADS) + 1, "two nets on one RP2040 pad"
RP_GPIO = tuple(p for p, n in sorted(RP_PINS.items()) if n.startswith("GPIO"))  # the 30 GPIO pads


def rp_pin(pad):
    """'GPIO26/ADC0' -> 'PIN_26' (the name RMK and embassy-rp use)."""
    return "PIN_" + RP_PINS[pad].split("/")[0][4:]


def pin_map():
    """The RMK pin names of the matrix, the status LED and the sound card (written to interface.json for the firmware)."""
    pad = {net: p for p, net in RP_FIXED.items()}
    return {"rows": [rp_pin(p) for p in ROW_PADS], "cols": [rp_pin(p) for p in COL_PADS],
            "status_led": rp_pin(LED_PAD),
            "sound": {"enable": rp_pin(pad["AUD_EN"]), "amplifier": rp_pin(pad["AMP_ON"]),
                      "vbus_sense": rp_pin(pad["VBUS_SENSE"])}}


# ------------------------------------------------------------------------------------------------------ parts

class Part:
    def __init__(self, ref, value, footprint, pins, lcsc=None, symbol=None, dnp=False, pcb_only=False, note=""):
        """pins: {number: (name, net)}; net None = not connected. symbol: KiCad symbol 'Lib:Name' or a custom id.
        pcb_only: mounting holes and stabilizers, which have no electrical meaning."""
        self.ref, self.value, self.footprint, self.lcsc = ref, value, footprint, lcsc
        self.pins = {str(k): v for k, v in pins.items()}
        self.symbol, self.dnp, self.pcb_only, self.note = symbol, dnp, pcb_only, note

    @property
    def nets(self):
        """{pin number: net} of the connected pins (what pcbnew needs)."""
        return {k: v[1] for k, v in self.pins.items() if v[1]}


def two(ref, value, footprint, lcsc, a, b, symbol, note=""):
    return Part(ref, value, footprint, {1: ("1", a), 2: ("2", b)}, lcsc, symbol, note=note)


def r0603(ref, value, lcsc, a, b, note=""):
    return two(ref, value, "Resistor_SMD:R_0603_1608Metric", lcsc, a, b, "Device:R", note)


def c0603(ref, value, lcsc, a, b, note=""):
    return two(ref, value, "Capacitor_SMD:C_0603_1608Metric", lcsc, a, b, "Device:C", note)


def r0402(ref, value, lcsc, a, b, note=""):
    return two(ref, value, "Resistor_SMD:R_0402_1005Metric", lcsc, a, b, "Device:R", note)


def c0402(ref, value, lcsc, a, b, note=""):
    return two(ref, value, "Capacitor_SMD:C_0402_1005Metric", lcsc, a, b, "Device:C", note)


def tantalum(ref, plus, note=""):
    """10 uF 16 V tantalum, A case: pin 1 (the bar on the body) is the positive end; the other end is ground."""
    return two(ref, "10uF 16V", "Capacitor_Tantalum_SMD:CP_EIA-3216-18_Kemet-A", LCSC["tant10u"], plus, "GND",
               "Device:C_Polarized", note)


def bead(ref, lcsc, a, b, note=""):
    return two(ref, "600R@100MHz", "Inductor_SMD:L_0603_1608Metric", lcsc, a, b, "Device:FerriteBead", note)


def tp(ref, net, d="1.5"):
    return Part(ref, net, "TestPoint:TestPoint_Pad_D%smm" % d, {1: ("1", net)}, symbol="Connector:TestPoint")


def button(ref, value, net, note):
    """TS-1187A 5.1 x 5.1 mm tact switch: pads 1 and 4 are diagonal, the contact whichever adjacent pair is joined
    inside."""
    return Part(ref, value, "lcsc:SW-SMD_4P-L5.1-W5.1-P3.70-LS6.5-TL_H1.5",
                {1: ("1", net), 2: ("2", None), 3: ("3", None), 4: ("4", "GND")}, LCSC["sw_reset"], "lira:SW_PUSH_4",
                note=note)


LCSC = {
    "rp2040": "C2040", "flash": "C97521", "xtal_mcu": "C20625731", "ap2112k": "C51118", "usblc6": "C7519",
    "led_red": "C2286", "usbc": "C165948", "sw_reset": "C318884",
    "r100k": "C25803", "r1k": "C21190", "r10k": "C25804", "r27": "C25190", "r5k1_0402": "C25905",
    "c10u": "C19702", "c4u7": "C19666", "c100n": "C14663",
    "socket": "C41430893", "diode": "C81598",
    # 0402 at the RP2040's pins (Hardware design with RP2040 2.1.2: decoupling close to the power pins)
    "c100n_0402": "C1525", "c1u_0402": "C52923", "c15p_0402": "C1548", "r1k_0402": "C11702",
    # VBUS: surge clamp, damped bulk capacitor, divider to the ADC
    "tvs5v": "C2857263", "c4u7_0805": "C1779", "r1R": "C22936", "r22k": "C31850", "r27k": "C22967", "c1n": "C1588",
    # sound card: hub, codec, amplifier, load switch, jack, 12 MHz crystal, and the passives not used elsewhere
    "ch334p": "C5373042", "hs100b": "C371351", "pam8908": "C33233", "tps22919": "C2149796", "jack": "C95562",
    "xtal12": "C9002", "c1u": "C15849", "c2u2": "C23630", "c100p": "C14858", "r22": "C23345", "r2k2": "C4190",
    "r1M": "C22935", "r1k2": "C22765", "bead": "C1002", "esd_jack": "C5158048",
    # where a ceramic capacitor would pick up the typing (it is a small piezo microphone): tantalum and C0G
    "tant10u": "C7171", "c100n_c0g": "C170182",
}

NOTES = [
    "USB: receptacle -> USBLC6 ESD array -> CH334P hub; port 3 goes to the RP2040 through 27 ohm (as on the Pico and in "
    "the design guide), port 4 to the sound card. One cable, two devices, each at its own full speed.",
    "RP2040 with the minimum circuit of Raspberry Pi's 'Hardware design with RP2040': 12 MHz crystal ABM8-272-T3 (the one "
    "Raspberry Pi qualified) with 2 x 15 pF and 1k in series on XOUT; W25Q128JV QSPI flash (16 MB) with a 10k pull-up on "
    "QSPI_SS; 100 nF (0402) on IOVDD 1, 22, 42, 49, on DVDD 23 and on ADC_AVDD, USB_VDD sharing IOVDD 49's as in the "
    "design guide, IOVDD 10 / 33 sharing 1's / 42's through a tie under the package and DVDD 50 VREG_VOUT's 1 uF "
    "through the 1.1 V ring under it; 1 uF on VREG_VIN and VREG_VOUT; TESTEN grounded.",
    "Programming: the RP2040's boot ROM is a USB drive (RPI-RP2). A blank board starts in it; BOOT (SW101, QSPI_SS to GND "
    "through 1k) held while plugging the cable enters it again; RESET (SW102) pulls RUN low. SWD pads for debugging.",
    "3.3 V: AP2112K-3.3 from VBUS, 1 uF in, 1 uF + 4.7 uF out; it also supplies the hub (V5 and VDD33 on 3.3 V, CH334 "
    "datasheet 6.4), so nothing but the regulator, the sound card's switch and the protection sits on VBUS.",
    "VBUS protection at the receptacle: SMF5.0A TVS, the first part VBUS meets, and 6.9 uF of bulk (4.7 + 2.2) damped "
    "by 1 ohm (hot-plug ringing). VBUS divider 22k / 27k at the receptacle, 1 nF at GPIO29 (ADC3).",
    "The sound card's 5 V is on GPIO0 (100k pull-down at the switch), the headphone amplifier's enable on GPIO1 (1M "
    "pull-down): both off until the firmware runs. It turns the sound card on when the host has configured the keyboard, "
    "the amplifier 0.2 s later, the amplifier off in USB suspend and as soon as VBUS starts to fall.",
]


def rp2040():
    """The RP2040, its flash, crystal, decoupling, buttons, status LED and test points; the USB-C receptacle, its ESD
    array and the 3.3 V regulator."""
    u1 = {pad: (name, RP_NETS.get(pad)) for pad, name in RP_PINS.items()}  # the unused GPIOs are left open
    usb = {}
    for p in ("A4", "A9", "B4", "B9"):
        usb[p] = ("VBUS", "VBUS")
    for p in ("A1", "A12", "B1", "B12"):
        usb[p] = ("GND", "GND")
    usb.update({"A5": ("CC1", "CC1"), "B5": ("CC2", "CC2"), "A6": ("D+", "USB_DP"), "B6": ("D+", "USB_DP"),
                "A7": ("D-", "USB_DN"), "B7": ("D-", "USB_DN"), "A8": ("SBU1", None), "B8": ("SBU2", None),
                "SH": ("SHIELD", "GND")})
    # one 100 nF per supply pin, except where Raspberry Pi's minimal design shares one for lack of room (Hardware design
    # with RP2040 2.1.2, Figures 5-6: "pins 48 and 49 share a single capacitor"): USB_VDD (48) shares IOVDD 49's (C6),
    # IOVDD 10 and 33, in the middle of the matrix lines' fan-out, share IOVDD 1's and 42's (C1, C5) through a tie
    # under the package, and DVDD 50 shares VREG_VOUT's 1 uF (C12) through the 1.1 V ring under it (behind the package
    # its neighbours leave no room for a track out)
    decoupling = {"C1": 1, "C3": 22, "C5": 42, "C6": 49, "C8": 43, "C9": 23}
    return [
        Part("U1", "RP2040", "Package_DFN_QFN:QFN-56-1EP_7x7mm_P0.4mm_EP3.2x3.2mm", u1, LCSC["rp2040"],
             "lira:RP2040", note="RP2040: 3.3 V I/O, 1.1 V core from its own regulator (VREG_VOUT -> DVDD)"),
        # --- 100 nF at every supply pin, 1 uF at the regulator's input and output: 0402, at the pins
        *[c0402(ref, "100nF", LCSC["c100n_0402"], RP_FIXED[pin], "GND",
                "at %s (pin %d)%s" % (RP_PINS[pin], pin, " and USB_VDD (pin 48)" if pin == 49 else ""))
          for ref, pin in decoupling.items()],
        c0402("C11", "1uF", LCSC["c1u_0402"], "3V3", "GND", "at VREG_VIN (pin 44)"),
        c0402("C12", "1uF", LCSC["c1u_0402"], "1V1", "GND", "at VREG_VOUT (pin 45)"),
        # --- 12 MHz crystal (Hardware design with RP2040 2.3.1: ABM8-272-T3, CL 10 pF, 2 x 15 pF, 1k on XOUT)
        Part("Y1", "12MHz", "Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm",
             {1: ("1", "XIN"), 2: ("G", "GND"), 3: ("3", "XOUT_X"), 4: ("G", "GND")}, LCSC["xtal_mcu"],
             "Device:Crystal_GND24", note="Abracon ABM8-272-T3: CL 10 pF, ESR <= 50 ohm"),
        c0402("C13", "15pF", LCSC["c15p_0402"], "XIN", "GND", "load: 2 x (10 pF - ~2.5 pF of board and pin)"),
        c0402("C14", "15pF", LCSC["c15p_0402"], "XOUT_X", "GND"),
        r0402("R1", "1k", LCSC["r1k_0402"], "XOUT", "XOUT_X", "limits the crystal's drive level"),
        # --- QSPI flash: W25Q128JV, 16 MB (the boot ROM's default second stage drives it)
        Part("U2", "W25Q128JVS", "Package_SO:SOIC-8_5.3x5.3mm_P1.27mm",
             {1: ("/CS", "QSPI_SS"), 2: ("DO(IO1)", "QSPI_SD1"), 3: ("/WP(IO2)", "QSPI_SD2"), 4: ("GND", "GND"),
              5: ("DI(IO0)", "QSPI_SD0"), 6: ("CLK", "QSPI_SCLK"), 7: ("/HOLD(IO3)", "QSPI_SD3"), 8: ("VCC", "3V3")},
             LCSC["flash"], "Memory_Flash:W25Q128JVS", note="W25Q128JVSIQ, SOIC-8 208 mil, next to the QSPI pins"),
        c0402("C15", "100nF", LCSC["c100n_0402"], "3V3", "GND", "at the flash's VCC"),
        r0603("R2", "10k", LCSC["r10k"], "3V3", "QSPI_SS", "keeps the flash deselected while the RP2040 starts"),
        # --- BOOT: QSPI_SS low at reset -> USB boot ROM (the Pico's BOOTSEL, through 1k as in the design guide)
        r0603("R3", "1k", LCSC["r1k"], "QSPI_SS", "BOOT"),
        button("SW101", "BOOT", "BOOT", "hold while plugging the cable (or pressing RESET): USB drive RPI-RP2"),
        # --- RESET: RUN held high by 10k (datasheet: tie it to IOVDD if there is no reset), button to GND
        r0603("R4", "10k", LCSC["r10k"], "3V3", "RESET", "RUN pull-up"),
        button("SW102", "RESET", "RESET", "pulls RUN low: the RP2040 restarts"),
        # --- USB: the RP2040 on hub port 3 through 27 ohm (as on the Pico and in the design guide)
        r0603("R5", "27", LCSC["r27"], "RP_DP", "MCU_DP", "USB D+ series resistor, at the RP2040"),
        r0603("R6", "27", LCSC["r27"], "RP_DN", "MCU_DN", "USB D- series resistor, at the RP2040 (D+ passes under it)"),
        # --- USB-C receptacle (sink), ESD array
        Part("J1", "USB-C", "Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12", usb, LCSC["usbc"],
             "Connector:USB_C_Receptacle_USB2.0_16P"),
        r0402("R108", "5.1k", LCSC["r5k1_0402"], "CC1", "GND", "USB-C sink: 5.1k on each CC"),
        r0402("R109", "5.1k", LCSC["r5k1_0402"], "CC2", "GND"),
        Part("U4", "USBLC6-2SC6", "Package_TO_SOT_SMD:SOT-23-6",
             {1: ("I/O1", "USB_DP"), 2: ("GND", "GND"), 3: ("I/O2", "USB_DN"), 4: ("I/O2", "USB_DN"),
              5: ("VBUS", "VBUS"), 6: ("I/O1", "USB_DP")}, LCSC["usblc6"], "Power_Protection:USBLC6-2SC6",
             note="ESD protection in line with the pair, right behind the receptacle"),
        # --- VBUS at the receptacle: a surge clamp, and a bulk capacitor damped by 1 ohm in series. A cable is ~1 uH;
        # into the board's ~1-2 uF of ceramic alone it rings on hot-plug (to 6.5-8 V), above the 6 V of the sound
        # card's switch; 6.9 uF + 1 ohm, a few times that ceramic and near its characteristic impedance (~0.7-1 ohm),
        # damps it (an RC snubber): simulated peak 5.0-5.7 V with ordinary ports and cables. Two capacitors, since one of
        # 10 uF would pass USB's limit (10 uF at attach): 8.9 uF nominal in all.
        Part("D108", "SMF5.0A", "Diode_SMD:D_SOD-123F", {1: ("K", "VBUS"), 2: ("A", "GND")}, LCSC["tvs5v"],
             "Device:D_Zener", note="5 V TVS (200 W), unidirectional, at the receptacle"),
        r0603("R7", "1", LCSC["r1R"], "VBUS", "VBUS_DAMP", "damping of the bulk capacitor (hot-plug ringing)"),
        two("C104", "4.7uF", "Capacitor_SMD:C_0805_2012Metric", LCSC["c4u7_0805"], "VBUS_DAMP", "GND", "Device:C",
            note="VBUS bulk, damped by R7 (25 V X5R: ~3.5 uF left at 5 V)"),
        c0603("C143", "2.2uF", LCSC["c2u2"], "VBUS_DAMP", "GND", "in parallel with C104: ~5 uF together at 5 V"),
        # --- VBUS sense for the firmware (unplug: amplifier off before the sound card's supply falls): 22k / 27k
        # (5.5 V -> 3.0 V at the ADC) at the receptacle, 1 nF against noise at the pin (tau 12 us)
        r0603("R8", "22k", LCSC["r22k"], "VBUS", "VBUS_SENSE", "VBUS divider, top"),
        r0603("R9", "27k", LCSC["r27k"], "VBUS_SENSE", "GND", "VBUS divider, bottom: 0.55 x VBUS on GPIO29 (ADC3)"),
        c0603("C16", "1nF", LCSC["c1n"], "VBUS_SENSE", "GND", "at the ADC pin"),
        # --- 3.3 V regulator from VBUS
        Part("U3", "AP2112K-3.3", "Package_TO_SOT_SMD:SOT-23-5",
             {1: ("VIN", "VBUS"), 2: ("GND", "GND"), 3: ("EN", "VBUS"), 4: ("NC", None), 5: ("VOUT", "3V3")},
             LCSC["ap2112k"], "Regulator_Linear:AP2112K-3.3", note="EN tied to VIN: always on"),
        c0603("C102", "1uF", LCSC["c1u"], "VBUS", "GND", "regulator input"),
        c0603("C108", "1uF", LCSC["c1u"], "3V3", "GND", "regulator output"),
        c0603("C103", "4.7uF", LCSC["c4u7"], "3V3", "GND", "3.3 V bulk, at the RP2040 (4.7 uF: USB inrush)"),
        # --- status LED (Caps Lock), active high
        Part("D103", "LED red", "LED_SMD:LED_0603_1608Metric", {1: ("K", "LED_RED_K"), 2: ("A", "LED_RED")},
             LCSC["led_red"], "Device:LED"),
        r0603("R107", "1k", LCSC["r1k"], "LED_RED_K", "GND"),
        # --- test points: SWD in front of the RP2040 (SWDIO, SWCLK, GND; RUN is on the RESET button), 3.3 V, VBUS
        tp("TP1", "SWDIO", "1.0"), tp("TP2", "SWCLK", "1.0"), tp("TP4", "GND", "1.0"), tp("TP3", "3V3", "1.0"),
        tp("TP6", "VBUS"),
    ]


AUDIO_NOTES = [
    "Codec: C-Media HS-100B, the headset chip of the CM108 family (crystal-free, 16 bit, DAC THD+N -72 dB, SNR 93 dB; ADC "
    "THD+N -84 dB, SNR 90 dB). MODE to ground: headset mode; PWRSEL and MSEL to its own 3.3 V (DREG33): 100 mA bus "
    "power, sidetone mixer on. The three have no internal pull, so they are tied directly. Unused pins are left open.",
    "Supply: VBUS through a TPS22919 load switch (soft start 1.3 ms, output discharge) to AUD_5V, ON from GPIO0: the "
    "sound card's capacitors are charged slowly. A hard switch-on would dip VBUS enough to reset the hub (CH334 datasheet "
    "6.1). A ferrite bead each for the codec's analog and digital supply and for the amplifier.",
    "Headphones: a PAM8908 amplifier with its own negative supply after LOL / LOR: outputs at 0 V, no coupling capacitors, "
    "31 mW into 32 ohm with this codec, THD+N 0.03 %. Gain 0 dB, -6 dB with JP3 closed (very sensitive earphones). Inputs "
    "single-ended through 1 uF (8 Hz). EN from GPIO1 through 22k: on 0.2 s after the supply, off in USB suspend and, when "
    "the cable is pulled, before the codec loses its supply (no click).",
    "Microphone: 3 V bias through 1.2k + 2.2k for phone headsets (Android: 1.8-2.9 V through 2.2k); 1k in series before "
    "MICIN against the step when a plug goes in; 2 x 100 nF into MICIN's 10k (corner at 72 Hz).",
    "No X5R / X7R capacitor where the typing could reach the microphone: those ceramics are piezoelectric and turn the "
    "shock of a keystroke into millivolts. The microphone's bias (C127), the codec's reference (C121) and the line-out bias "
    "(C122) are tantalum, the two microphone coupling capacitors (C129, C141) are C0G.",
    "D105-D107 are bidirectional ESD clamps (PESD5V0S1BA) on the jack's left, right and microphone contacts, between "
    "the jack and the ferrites: the headphone outputs swing below ground, so the clamp must be bidirectional.",
]


def audio():
    """The sound card: CH334P USB 2.0 hub between the receptacle and the RP2040, HS-100B USB audio codec on a hub port,
    PAM8908 headphone amplifier, 3.5 mm headset jack (CTIA: tip = left, ring 1 = right, ring 2 = ground, sleeve =
    microphone). The codec and the amplifier run from AUD_5V, switched by a TPS22919 that the RP2040 turns on
    (AUD_EN); the amplifier has its own enable from the RP2040 (AMP_ON)."""
    hub = {1: ("XO", "HUB_XO"), 2: ("XI", "HUB_XI"), 3: ("DM4", "AUD_DN"), 4: ("DP4", "AUD_DP"),
           5: ("DM3", "MCU_DN"), 6: ("DP3", "MCU_DP"), 7: ("DM2", None), 8: ("DP2", None), 9: ("DM1", None),
           10: ("DP1", None), 11: ("DMU", "USB_DN"), 12: ("DPU", "USB_DP"), 13: ("RESET#/CDP", None),
           14: ("PGANG", None), 15: ("V5", "3V3"), 16: ("VDD33", "3V3"), 17: ("GND", "GND")}
    # HS-100B datasheet 4.1-4.3; the pins it calls N.C. are left open, like the EEPROM port, the LEDs, the mute and
    # volume keys (internal pull-ups) and the power switch output
    names = {n: "NC" for n in range(1, 49)}
    names.update({1: "DR", 2: "DW", 3: "SK", 4: "CS", 5: "MUTER", 6: "PWRSEL", 7: "DREG18", 8: "DREG33", 10: "MODE",
                  11: "LEDO", 12: "DVSS", 17: "MUTEP", 19: "LEDR", 20: "TEST", 25: "AVSS", 26: "VBIAS", 27: "VREF",
                  28: "MICIN", 29: "AVDD", 30: "LOL", 31: "LOBS", 32: "LOR", 33: "AVSS", 34: "AVDD", 35: "DVDD",
                  36: "DVSS", 39: "AREG36", 40: "MSEL", 41: "VOLUP", 42: "PDSW", 43: "USBDP", 44: "USBDM", 47: "VOLDN"})
    nets = {6: "DREG33", 7: "DREG18", 8: "DREG33", 10: "GND", 12: "GND", 20: "GND", 25: "GND", 26: "VBIAS", 27: "VREF",
            28: "MICIN", 29: "AUD_AVDD", 30: "LOL", 31: "LOBS", 32: "LOR", 33: "GND", 34: "AUD_AVDD", 35: "AUD_DVDD",
            36: "GND", 39: "AREG36", 40: "DREG33", 43: "CM_DP", 44: "CM_DN"}
    codec = {n: (names[n], nets.get(n)) for n in names}
    amp = {1: ("INL-", "AMP_INL"), 2: ("INL+", "GND"), 3: ("INR+", "GND"), 4: ("INR-", "AMP_INR"),
           5: ("OUTR", "HPR2"), 6: ("G0", "AMP_G0"), 7: ("G1", "GND"), 8: ("HPVSS", "AMP_VSS"), 9: ("CAP-", "AMP_CPN"),
           10: ("PGND", "GND"), 11: ("CAP+", "AMP_CPP"), 12: ("HPVDD", "AMP_VDDH"), 13: ("EN", "AMP_EN"),
           14: ("PVDD", "AMP_5V"), 15: ("SGND", "GND"), 16: ("OUTL", "HPL2"), 17: ("EP", "GND")}
    return [
        # --- hub (CH334P datasheet V2.91): 12 MHz crystal without load capacitors (they are inside the chip). Powered
        # from the 3.3 V rail, V5 and VDD33 together (datasheet 6.4, "on-board embedded hub": recommended when there is
        # a 3.3 V supply; one 1 uF is then enough): nothing of the hub is on VBUS, whose 5.5 V is the V5 pin's
        # absolute maximum
        Part("U5", "CH334P", "Package_DFN_QFN:WCH_QFN-16-1EP_3x3mm_P0.5mm_EP1.8x1.8mm", hub, LCSC["ch334p"],
             "lira:CH334P", note="USB 2.0 hub: upstream to the receptacle, port 3 RP2040, port 4 sound card"),
        Part("Y2", "12MHz", "Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm",
             {1: ("1", "HUB_XI"), 2: ("G", "GND"), 3: ("3", "HUB_XO"), 4: ("G", "GND")}, LCSC["xtal12"],
             "Device:Crystal_GND24", note="no load capacitors: the CH334 has them inside"),
        c0603("C110", "1uF", LCSC["c1u"], "3V3", "GND", "hub V5 + VDD33 (3.3 V supply, datasheet 6.4)"),
        c0603("C112", "100nF", LCSC["c100n"], "3V3", "GND", "hub VDD33"),
        # --- codec: USB through 22R, supplies from the switched 5 V through ferrite beads
        Part("U6", "HS-100B", "Package_QFP:LQFP-48_7x7mm_P0.5mm", codec, LCSC["hs100b"], "lira:HS-100B",
             note="USB audio codec, crystal-free; -15 to 70 C"),
        r0603("R110", "22", LCSC["r22"], "AUD_DP", "CM_DP", "series resistor at the codec's D+"),
        r0603("R111", "22", LCSC["r22"], "AUD_DN", "CM_DN", "series resistor at the codec's D-"),
        # --- the sound card's 5 V: a TPS22919 switched by the RP2040 (GPIO0, AUD_EN), soft start; its pull-down
        # keeps it off while the RP2040 starts and in the boot ROM (QOD through 1k for a slow fall)
        Part("U8", "TPS22919", "Package_TO_SOT_SMD:SOT-363_SC-70-6",
             {1: ("IN", "VBUS"), 2: ("GND", "GND"), 3: ("ON", "AUD_EN"), 4: ("NC", None), 5: ("QOD", "AUD_QOD"),
              6: ("VOUT", "AUD_5V")}, LCSC["tps22919"], "lira:TPS22919",
             note="load switch, ON from the RP2040: soft start of the sound card's supply"),
        r0603("R119", "100k", LCSC["r100k"], "AUD_EN", "GND", "keeps the sound card off until the firmware runs"),
        c0603("C130", "1uF", LCSC["c1u"], "VBUS", "GND", "load switch input"),
        r0603("R118", "1k", LCSC["r1k"], "AUD_QOD", "AUD_5V", "output discharge, once the switch is off"),
        bead("L101", LCSC["bead"], "AUD_5V", "AUD_AVDD", "analog supply filter"),
        bead("L102", LCSC["bead"], "AUD_5V", "AUD_DVDD", "digital supply filter"),
        c0603("C113", "10uF", LCSC["c10u"], "AUD_5V", "GND", "bulk on the switched 5 V, at the sound card"),
        c0603("C114", "100nF", LCSC["c100n"], "AUD_5V", "GND", "load switch output"),
        c0603("C115", "100nF", LCSC["c100n"], "AUD_DVDD", "GND", "at DVDD (pin 35)"),
        c0603("C116", "4.7uF", LCSC["c4u7"], "AUD_DVDD", "GND"),
        c0603("C117", "100nF", LCSC["c100n"], "AUD_AVDD", "GND", "at AVDD (pin 34)"),
        c0603("C142", "4.7uF", LCSC["c4u7"], "AUD_AVDD", "GND"),
        c0402("C140", "100nF", LCSC["c100n_0402"], "AUD_AVDD", "GND", "at AVDD (pin 29)"),
        c0603("C118", "1uF", LCSC["c1u"], "DREG18", "GND", "1.8 V core regulator"),
        c0603("C119", "100nF", LCSC["c100n"], "DREG33", "GND", "3.3 V I/O regulator"),
        c0603("C120", "10uF", LCSC["c10u"], "AREG36", "GND", "3.6 V analog regulator"),
        tantalum("C121", "VREF", "bandgap reference: tantalum, not a (microphonic) ceramic"),
        tantalum("C122", "LOBS", "line-out bias: tantalum, not a (microphonic) ceramic"),
        # --- headphone amplifier (PAM8908: outputs at 0 V, no coupling capacitors)
        Part("U7", "PAM8908", "Package_DFN_QFN:WQFN-16-1EP_3x3mm_P0.5mm_EP1.68x1.68mm", amp, LCSC["pam8908"],
             "lira:PAM8908", note="headphone amplifier, 31 mW into 32 ohm; gain 0 dB, -6 dB with JP3 closed"),
        bead("L105", LCSC["bead"], "AUD_5V", "AMP_5V", "amplifier supply filter (HPL2 passes under it)"),
        c0603("C123", "1uF", LCSC["c1u"], "LOL", "AMP_INL", "left input coupling (19.8k: 8 Hz); LOR passes under it"),
        c0603("C126", "1uF", LCSC["c1u"], "LOR", "AMP_INR", "right input coupling"),
        c0603("C133", "2.2uF", LCSC["c2u2"], "AMP_5V", "GND", "amplifier supply, within 5 mm of the pin"),
        c0603("C134", "2.2uF", LCSC["c2u2"], "AMP_VDDH", "GND", "HPVDD (internal supply, nothing else on it)"),
        c0603("C135", "1uF", LCSC["c1u"], "AMP_VSS", "GND", "HPVSS (charge pump output)"),
        c0603("C136", "1uF", LCSC["c1u"], "AMP_CPP", "AMP_CPN", "charge pump flying capacitor"),
        r0603("R112", "100k", LCSC["r100k"], "AMP_EN", "AMP_G0", "G0 high with EN: 0 dB"),
        Part("JP3", "-6 dB", "Jumper:SolderJumper-2_P1.3mm_Open_RoundedPad1.0x1.5mm",
             {1: ("A", "AMP_G0"), 2: ("B", "GND")}, symbol="Jumper:SolderJumper_2_Open",
             note="closed: amplifier gain -6 dB, for very sensitive earphones"),
        # amplifier enable from the RP2040 (GPIO1, AMP_ON): on after the sound card's supply has settled, off first
        # when VBUS starts to fall or the host suspends. 22k in series: EN never pushes a current that matters into an
        # unpowered amplifier (EN must stay below PVDD + 0.3 V); 1M holds it low while the RP2040 starts
        r0603("R124", "22k", LCSC["r22k"], "AMP_ON", "AMP_EN", "series: limits EN's current (HPL2 passes under it)"),
        r0603("R113", "1M", LCSC["r1M"], "AMP_EN", "GND", "amplifier off while the RP2040 starts"),
        bead("L103", LCSC["bead"], "HPL2", "HP_L"),
        c0603("C124", "100pF", LCSC["c100p"], "HP_L", "GND"),
        bead("L104", LCSC["bead"], "HPR2", "HP_R"),
        c0603("C125", "100pF", LCSC["c100p"], "HP_R", "GND"),
        # --- microphone: bias 1.2k + 10 uF filter + 2.2k, 1k + 2 x 100 nF into MICIN, 100 pF at the jack
        r0603("R114", "1.2k", LCSC["r1k2"], "VBIAS", "MICB", "microphone bias"),
        tantalum("C127", "MICB", "bias filter: tantalum, not a (microphonic) ceramic"),
        r0603("R115", "2.2k", LCSC["r2k2"], "MICB", "MIC", "bias resistor of the microphone (phone headsets)"),
        c0603("C128", "100pF", LCSC["c100p"], "MIC", "GND"),
        r0603("R116", "1k", LCSC["r1k"], "MIC", "MICR", "limits the step into MICIN when a plug goes in"),
        *[two(ref, "100nF C0G", "Capacitor_SMD:C_1206_3216Metric", LCSC["c100n_c0g"], "MICR", "MICIN", "Device:C",
              note="microphone coupling, two in parallel: C0G, not microphonic, no polarity") for ref in ("C129", "C141")],
        Part("J3", "PJ-320D-4A", "Connector_Audio:Jack_3.5mm_KoreanHropartsElec_PJ-320D-4A_Horizontal",
             {"T": ("T", "HP_L"), "R1": ("R1", "HP_R"), "R2": ("R2", "GND"), "S": ("S", "MIC")}, LCSC["jack"],
             "Connector_Audio:AudioJack4", note="3.5 mm headset jack, CTIA: tip L, ring 1 R, ring 2 GND, sleeve mic"),
        # ESD clamps at the jack. Bidirectional: the amplifier's outputs swing below GND, so a diode-to-GND array would
        # clip the negative half of the waveform.
        two("D105", "PESD5V0", "Diode_SMD:D_SOD-323", LCSC["esd_jack"], "HP_L", "GND", "Device:D_TVS",
            note="bidirectional ESD clamp, left headphone output"),
        two("D106", "PESD5V0", "Diode_SMD:D_SOD-323", LCSC["esd_jack"], "HP_R", "GND", "Device:D_TVS",
            note="bidirectional ESD clamp, right headphone output"),
        two("D107", "PESD5V0", "Diode_SMD:D_SOD-323", LCSC["esd_jack"], "MIC", "GND", "Device:D_TVS",
            note="ESD clamp, microphone contact"),
    ]


# Copper paths measured on the finished PCB (pcb/verify_netlist.py, pcb/layout_metrics.py) and judged by
# pcb/check_circuit.py (G01): (kind, net, from (ref, pad), to (ref, pad)).
LAYOUT_PAIRS = [
    # the RP2040's supply pins
    *[("decoupling", RP_FIXED[pin], ("U1", pin), (ref, 1)) for pin, ref in (
        (1, "C1"), (22, "C3"), (42, "C5"), (48, "C6"), (49, "C6"), (43, "C8"), (23, "C9"))],
    ("decoupling_shared", "3V3", ("U1", 10), ("C1", 1)), ("decoupling_shared", "3V3", ("U1", 33), ("C5", 1)),
    ("decoupling_shared", "1V1", ("U1", 50), ("C12", 1)),
    ("regulator", "3V3", ("U1", 44), ("C11", 1)), ("regulator", "1V1", ("U1", 45), ("C12", 1)),
    # the other chips' supplies: flash, 3.3 V regulator, hub, load switch, codec, amplifier
    ("decoupling", "3V3", ("U2", 8), ("C15", 1)),
    ("supply", "VBUS", ("U3", 1), ("C102", 1)), ("supply", "3V3", ("U3", 5), ("C108", 1)),
    ("supply", "3V3", ("U5", 15), ("C110", 1)), ("decoupling", "3V3", ("U5", 16), ("C112", 1)),
    ("supply", "VBUS", ("U8", 1), ("C130", 1)), ("decoupling", "AUD_5V", ("U8", 6), ("C114", 1)),
    ("decoupling", "AUD_DVDD", ("U6", 35), ("C115", 1)),
    ("decoupling", "AUD_AVDD", ("U6", 29), ("C140", 1)), ("decoupling", "AUD_AVDD", ("U6", 34), ("C117", 1)),
    ("codec_ref", "DREG18", ("U6", 7), ("C118", 1)), ("codec_ref", "DREG33", ("U6", 8), ("C119", 1)),
    ("codec_ref", "AREG36", ("U6", 39), ("C120", 1)), ("codec_ref", "VREF", ("U6", 27), ("C121", 1)),
    ("codec_ref", "LOBS", ("U6", 31), ("C122", 1)),
    ("supply", "AMP_5V", ("U7", 14), ("C133", 1)),
    ("charge_pump", "AMP_VDDH", ("U7", 12), ("C134", 1)), ("charge_pump", "AMP_VSS", ("U7", 8), ("C135", 1)),
    ("charge_pump", "AMP_CPP", ("U7", 11), ("C136", 1)), ("charge_pump", "AMP_CPN", ("U7", 9), ("C136", 2)),
    # the two crystals
    ("crystal", "XIN", ("U1", 20), ("Y1", 1)), ("crystal", "XOUT", ("U1", 21), ("R1", 1)),
    ("crystal", "XOUT_X", ("R1", 2), ("Y1", 3)),
    ("crystal_load", "XIN", ("Y1", 1), ("C13", 1)), ("crystal_load", "XOUT_X", ("Y1", 3), ("C14", 1)),
    ("crystal", "HUB_XI", ("U5", 2), ("Y2", 1)), ("crystal", "HUB_XO", ("U5", 1), ("Y2", 3)),
    # USB
    ("usb_termination", "RP_DP", ("U1", 47), ("R5", 1)), ("usb_termination", "RP_DN", ("U1", 46), ("R6", 1)),
    ("usb_termination", "CM_DP", ("U6", 43), ("R110", 2)), ("usb_termination", "CM_DN", ("U6", 44), ("R111", 2)),
    ("usb_hs", "USB_DP", ("J1", "A6"), ("U5", 12)), ("usb_hs", "USB_DN", ("J1", "B7"), ("U5", 11)),
    ("usb_fs", "MCU_DP", ("R5", 2), ("U5", 6)), ("usb_fs", "MCU_DN", ("R6", 2), ("U5", 5)),
    ("usb_fs", "AUD_DP", ("R110", 1), ("U5", 4)), ("usb_fs", "AUD_DN", ("R111", 1), ("U5", 3)),
    # the clamps, between the connectors and what they protect
    ("jack_esd", "HP_L", ("J3", "T"), ("D105", 1)), ("jack_esd", "HP_R", ("J3", "R1"), ("D106", 1)),
    ("jack_esd", "MIC", ("J3", "S"), ("D107", 1)),
    ("vbus_clamp", "VBUS", ("J1", "A9"), ("D108", 1)),
]


def matrix(keys):
    """Switches and diodes of the key matrix (col2row: column -> switch -> diode -> row)."""
    parts = []
    for i, k in enumerate(sorted(keys, key=lambda k: (k.row, k.col)), start=1):
        col, row, sd = "COL%d" % k.col, "ROW%d" % k.row, "SD%d" % i
        size = max(k.w, k.h)
        fp = "Switch_Keyboard_Hotswap_Kailh:SW_Hotswap_Kailh_MX_%.2fu%s" % (size, "_90deg" if k.h > k.w else "")
        parts.append(Part("SW%d" % i, k.label, fp, {1: ("1", col), 2: ("2", sd)}, LCSC["socket"], "Switch:SW_Push",
                          note="(%d,%d)" % (k.row, k.col)))
        parts.append(Part("D%d" % i, "1N4148W", "Diode_SMD:D_SOD-123", {1: ("K", row), 2: ("A", sd)}, LCSC["diode"],
                          "Device:D"))
    return parts


def electronics():
    """Everything that is not the key matrix, sound card included."""
    return rp2040() + audio()


def to_json(parts, extra=None):
    """Netlist for the automated checks: parts with pin names and nets, and nets with members."""
    out = {"parts": {}, "nets": {}}
    for p in parts:
        if p.pcb_only:
            continue
        out["parts"][p.ref] = {"value": p.value, "footprint": p.footprint, "lcsc": p.lcsc, "dnp": p.dnp,
                               "note": p.note, "pins": {n: {"name": v[0], "net": v[1]} for n, v in p.pins.items()}}
        for n, (name, net) in p.pins.items():
            if net:
                out["nets"].setdefault(net, []).append([p.ref, n])
    out["nets"] = {k: sorted(v) for k, v in sorted(out["nets"].items())}
    if extra:
        out.update(extra)
    return out

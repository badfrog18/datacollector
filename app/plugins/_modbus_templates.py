"""Gerätevorlagen für Modbus TCP/RTU.

Adressen sind Protokoll-Adressen (0-basiert, so wie sie auf dem Bus übertragen werden).
Beim Übernehmen werden sie an die Adressierung der Verbindung angepasst.
Felder: (Name, Beschreibung, Registertyp, Adresse, Datentyp, Faktor, SF-Register, Ungültig-Wert, Unit-ID)
"""
HR, IR = "Holding Register (FC3)", "Input Register (FC4)"

# SMA Sunny Boy / Tripower (SMA-Modbus, Unit-ID 3). FIX1 = 0,1, FIX2 = 0,01, FIX3 = 0,001
_S32, _U32, _U64 = "0x80000000", "0xFFFFFFFF", "0xFFFFFFFFFFFFFFFF"
SMA = [
    ("ac_leistung", "AC-Leistung gesamt [W]", HR, 30775, "INT32", 1, None, _S32, 3),
    ("ertrag_gesamt", "Gesamtertrag [Wh]", HR, 30529, "UINT32", 1, None, _U32, 3),
    ("ertrag_tag", "Tagesertrag [Wh]", HR, 30535, "UINT32", 1, None, _U32, 3),
    ("spannung_l1", "Netzspannung L1 [V]", HR, 30783, "UINT32", 0.01, None, _U32, 3),
    ("spannung_l2", "Netzspannung L2 [V]", HR, 30785, "UINT32", 0.01, None, _U32, 3),
    ("spannung_l3", "Netzspannung L3 [V]", HR, 30787, "UINT32", 0.01, None, _U32, 3),
    ("frequenz", "Netzfrequenz [Hz]", HR, 30803, "UINT32", 0.01, None, _U32, 3),
    ("strom_l1", "Netzstrom L1 [A]", HR, 30977, "INT32", 0.001, None, _S32, 3),
    ("dc_a_strom", "DC-Eingang A Strom [A]", HR, 30769, "INT32", 0.001, None, _S32, 3),
    ("dc_a_spannung", "DC-Eingang A Spannung [V]", HR, 30771, "INT32", 0.01, None, _S32, 3),
    ("dc_a_leistung", "DC-Eingang A Leistung [W]", HR, 30773, "INT32", 1, None, _S32, 3),
    ("dc_b_strom", "DC-Eingang B Strom [A]", HR, 30957, "INT32", 0.001, None, _S32, 3),
    ("dc_b_spannung", "DC-Eingang B Spannung [V]", HR, 30959, "INT32", 0.01, None, _S32, 3),
    ("dc_b_leistung", "DC-Eingang B Leistung [W]", HR, 30961, "INT32", 1, None, _S32, 3),
    ("temperatur", "Innentemperatur [°C]", HR, 30953, "INT32", 0.1, None, _S32, 3),
    ("status", "Zustand (307 = Ok, 455 = Warnung, 35 = Fehler, 303 = Aus)", HR, 30201, "UINT32", 1, None, _U32, 3),
]

# Fronius Symo/Primo/Gen24 – SunSpec "float" (Modell 111–113, Unit-ID 1).
FRONIUS = [(n, l, HR, a, "FLOAT32", 1, None, None, None) for n, l, a in [
    ("ac_strom", "AC-Strom gesamt [A]", 40071),
    ("strom_l1", "AC-Strom L1 [A]", 40073), ("strom_l2", "AC-Strom L2 [A]", 40075), ("strom_l3", "AC-Strom L3 [A]", 40077),
    ("spannung_l1", "Spannung L1-N [V]", 40085), ("spannung_l2", "Spannung L2-N [V]", 40087),
    ("spannung_l3", "Spannung L3-N [V]", 40089),
    ("ac_leistung", "AC-Leistung [W]", 40091), ("frequenz", "Netzfrequenz [Hz]", 40093),
    ("scheinleistung", "Scheinleistung [VA]", 40095), ("blindleistung", "Blindleistung [var]", 40097),
    ("leistungsfaktor", "Leistungsfaktor [%]", 40099), ("ertrag_gesamt", "Gesamtertrag [Wh]", 40101),
    ("dc_strom", "DC-Strom [A]", 40103), ("dc_spannung", "DC-Spannung [V]", 40105), ("dc_leistung", "DC-Leistung [W]", 40107),
    ("temperatur", "Temperatur Gehäuse [°C]", 40109),
]] + [("status", "Betriebszustand (SunSpec: 4 = Einspeisung)", HR, 40117, "UINT16", 1, None, "0xFFFF", None)]

# SolarEdge und andere SunSpec-Wechselrichter mit Integer + Skalierungsfaktor (Modell 101–103, Unit-ID 1).
_I16, _U16 = "0x8000", "0xFFFF"
SUNSPEC_INT = [
    ("ac_strom", "AC-Strom gesamt [A]", HR, 40071, "UINT16", 1, 40075, _U16, None),
    ("strom_l1", "AC-Strom L1 [A]", HR, 40072, "UINT16", 1, 40075, _U16, None),
    ("strom_l2", "AC-Strom L2 [A]", HR, 40073, "UINT16", 1, 40075, _U16, None),
    ("strom_l3", "AC-Strom L3 [A]", HR, 40074, "UINT16", 1, 40075, _U16, None),
    ("spannung_l1", "Spannung L1-N [V]", HR, 40079, "UINT16", 1, 40082, _U16, None),
    ("spannung_l2", "Spannung L2-N [V]", HR, 40080, "UINT16", 1, 40082, _U16, None),
    ("spannung_l3", "Spannung L3-N [V]", HR, 40081, "UINT16", 1, 40082, _U16, None),
    ("ac_leistung", "AC-Leistung [W]", HR, 40083, "INT16", 1, 40084, _I16, None),
    ("frequenz", "Netzfrequenz [Hz]", HR, 40085, "UINT16", 1, 40086, _U16, None),
    ("scheinleistung", "Scheinleistung [VA]", HR, 40087, "INT16", 1, 40088, _I16, None),
    ("blindleistung", "Blindleistung [var]", HR, 40089, "INT16", 1, 40090, _I16, None),
    ("leistungsfaktor", "Leistungsfaktor [%]", HR, 40091, "INT16", 1, 40092, _I16, None),
    ("ertrag_gesamt", "Gesamtertrag [Wh]", HR, 40093, "UINT32", 1, 40095, None, None),
    ("dc_strom", "DC-Strom [A]", HR, 40096, "UINT16", 1, 40097, _U16, None),
    ("dc_spannung", "DC-Spannung [V]", HR, 40098, "UINT16", 1, 40099, _U16, None),
    ("dc_leistung", "DC-Leistung [W]", HR, 40100, "INT16", 1, 40101, _I16, None),
    ("temperatur", "Kühlkörpertemperatur [°C]", HR, 40103, "INT16", 1, 40106, _I16, None),
    ("status", "Betriebszustand (4 = Einspeisung)", HR, 40107, "UINT16", 1, None, _U16, None),
]

# Eastron SDM630 / SDM120 / SDM72 (meist RS485, Input-Register, FLOAT32).
SDM = [(n, l, IR, a, "FLOAT32", 1, None, None, None) for n, l, a in [
    ("spannung_l1", "Spannung L1 [V]", 0), ("spannung_l2", "Spannung L2 [V]", 2), ("spannung_l3", "Spannung L3 [V]", 4),
    ("strom_l1", "Strom L1 [A]", 6), ("strom_l2", "Strom L2 [A]", 8), ("strom_l3", "Strom L3 [A]", 10),
    ("leistung_l1", "Leistung L1 [W]", 12), ("leistung_l2", "Leistung L2 [W]", 14), ("leistung_l3", "Leistung L3 [W]", 16),
    ("leistung", "Leistung gesamt [W]", 52), ("frequenz", "Frequenz [Hz]", 70),
    ("bezug_kwh", "Bezug gesamt [kWh]", 72), ("einspeisung_kwh", "Einspeisung gesamt [kWh]", 74),
    ("energie_kwh", "Energie gesamt [kWh]", 342),
]]

# Fronius Smart Meter am Wechselrichter (SunSpec Float Modell 213, Unit-ID 200; Abfrage über den Wechselrichter).
FRONIUS_METER = [(n, l, HR, a, "FLOAT32", 1, None, None, 200) for n, l, a in [
    ("strom", "Strom gesamt [A]", 40071),
    ("strom_l1", "Strom L1 [A]", 40073), ("strom_l2", "Strom L2 [A]", 40075), ("strom_l3", "Strom L3 [A]", 40077),
    ("spannung_l1", "Spannung L1-N [V]", 40081), ("spannung_l2", "Spannung L2-N [V]", 40083),
    ("spannung_l3", "Spannung L3-N [V]", 40085), ("frequenz", "Frequenz [Hz]", 40095),
    ("leistung", "Wirkleistung gesamt [W] (Vorzeichen je nach Einbauort prüfen)", 40097),
    ("leistung_l1", "Wirkleistung L1 [W]", 40099), ("leistung_l2", "Wirkleistung L2 [W]", 40101),
    ("leistung_l3", "Wirkleistung L3 [W]", 40103), ("scheinleistung", "Scheinleistung [VA]", 40105),
    ("blindleistung", "Blindleistung [var]", 40113), ("leistungsfaktor", "Leistungsfaktor", 40121),
    ("energie_export", "Energie exportiert [Wh]", 40129), ("energie_import", "Energie importiert [Wh]", 40137),
]]

# KEBA KeContact P30 x-Serie / P40 über Modbus TCP (Unit-ID 255, Port 502, alle Werte UINT32).
KEBA = [(n, l, HR, a, "UINT32", f, None, None, 255) for n, l, a, f in [
    ("ladezustand", "Ladezustand (0 Start, 1 nicht bereit, 2 bereit, 3 lädt, 4 Fehler, 5 unterbrochen)", 1000, 1),
    ("kabelzustand", "Kabelzustand (7 = Fahrzeug gesteckt und verriegelt)", 1004, 1),
    ("fehlercode", "Fehlercode", 1006, 1),
    ("strom_l1", "Ladestrom L1 [A]", 1008, 0.001), ("strom_l2", "Ladestrom L2 [A]", 1010, 0.001),
    ("strom_l3", "Ladestrom L3 [A]", 1012, 0.001),
    ("leistung", "Ladeleistung [W]", 1020, 0.001),
    ("energie_gesamt", "Energie gesamt [kWh]", 1036, 0.0001),
    ("spannung_l1", "Spannung L1 [V]", 1040, 1), ("spannung_l2", "Spannung L2 [V]", 1042, 1),
    ("spannung_l3", "Spannung L3 [V]", 1044, 1),
    ("leistungsfaktor", "Leistungsfaktor [%]", 1046, 0.1),
    ("max_strom", "Vorgabe Ladestrom [A]", 1100, 0.001),
    ("energie_sitzung", "Energie aktuelle Ladung [kWh]", 1502, 0.0001),
]]

# --- Wallboxen (Register laut Herstellerdokumentation; Quelle u. a. evcc) ---
# Alfen Eve (Modbus-TCP-Lizenz „Active Load Balancing“ nötig), Ladepunkt = Unit-ID 1, Float32
ALFEN = [(n, l, HR, a, t, f, None, None, 1) for n, l, a, t, f in [
    ("spannung_l1", "Spannung L1 [V]", 306, "FLOAT32", 1), ("spannung_l2", "Spannung L2 [V]", 308, "FLOAT32", 1),
    ("spannung_l3", "Spannung L3 [V]", 310, "FLOAT32", 1),
    ("strom_l1", "Strom L1 [A]", 320, "FLOAT32", 1), ("strom_l2", "Strom L2 [A]", 322, "FLOAT32", 1),
    ("strom_l3", "Strom L3 [A]", 324, "FLOAT32", 1),
    ("leistung", "Ladeleistung [W]", 344, "FLOAT32", 1),
    ("energie_gesamt", "Energie gesamt [kWh]", 374, "FLOAT64", 0.001),
    ("max_strom", "Strom-Vorgabe [A]", 1210, "FLOAT32", 1),
    ("phasen", "Phasen (1/3)", 1215, "UINT16", 1),
]] + [("zustand", "Zustand (Mode 3: A, B1, C2 …)", HR, 1201, "STRING", 1, None, None, 1, {"length": 5})]

# Phoenix Contact EV-Charge-Control / Wallbe (Unit-ID 255), 32-Bit-Werte mit niederwertigem Wort zuerst
_CD = "CDAB (Word Swap)"
PHOENIX = [(n, l, IR, a, t, f, None, None, 255, {"byte_order": _CD}) for n, l, a, t, f in [
    ("spannung_l1", "Spannung L1 [V]", 108, "INT32", 1), ("spannung_l2", "Spannung L2 [V]", 110, "INT32", 1),
    ("spannung_l3", "Spannung L3 [V]", 112, "INT32", 1),
    ("strom_l1", "Strom L1 [A]", 114, "INT32", 1), ("strom_l2", "Strom L2 [A]", 116, "INT32", 1),
    ("strom_l3", "Strom L3 [A]", 118, "INT32", 1),
    ("leistung", "Ladeleistung [W]", 120, "INT32", 1),
    ("ladedauer", "Ladedauer [s]", 102, "UINT32", 1),
]] + [
    ("zustand", "Zustand (A frei, B Auto da, C lädt, D, E/F Fehler)", IR, 100, "STRING", 1, None, None, 255,
     {"length": 1, "byte_order": "BADC (Byte Swap)"}),
    ("energie_gesamt", "Energie gesamt [kWh] (Phoenix; Wallbe siehe unten)", HR, 904, "UINT32", 0.001, None, None, 255,
     {"byte_order": _CD}),
    ("energie_gesamt_wallbe", "Energie gesamt [kWh] (Wallbe)", HR, 2980, "UINT64", 0.001, None, None, 255,
     {"byte_order": _CD}),
]

# Webasto Unite / Vestel EVC04 / Ampure Unite (Unit-ID 255, Input-Register)
VESTEL = [(n, l, IR, a, t, f, None, None, 255) for n, l, a, t, f in [
    ("zustand", "Ladezustand (0 kein Laden, 1 lädt)", 1001, "UINT16", 1),
    ("kabel", "Kabel (0 nicht gesteckt, 2/3 Fahrzeug verbunden)", 1004, "UINT16", 1),
    ("strom_l1", "Strom L1 [A]", 1008, "UINT16", 0.001), ("strom_l2", "Strom L2 [A]", 1010, "UINT16", 0.001),
    ("strom_l3", "Strom L3 [A]", 1012, "UINT16", 0.001),
    ("spannung_l1", "Spannung L1 [V]", 1014, "UINT16", 1), ("spannung_l2", "Spannung L2 [V]", 1016, "UINT16", 1),
    ("spannung_l3", "Spannung L3 [V]", 1018, "UINT16", 1),
    ("leistung", "Ladeleistung [W]", 1020, "UINT32", 1),
    ("energie_gesamt", "Energie gesamt [kWh]", 1036, "UINT32", 0.1),
    ("energie_ladung", "Energie aktuelle Ladung [kWh]", 1502, "UINT32", 0.001),
    ("ladedauer", "Ladedauer [s]", 1508, "UINT32", 1),
]]

# Webasto Next / Ampure Next (Unit-ID 255)
WEBASTO_NEXT = [
    ("zustand", "Zustand (0 frei, 1/4 Fahrzeug verbunden, 3 lädt, 7 Fehler)", HR, 1000, "UINT16", 1, None, None, 255),
    ("strom_l1", "Strom L1 [A]", IR, 1008, "UINT16", 0.001, None, None, 255),
    ("strom_l2", "Strom L2 [A]", IR, 1010, "UINT16", 0.001, None, None, 255),
    ("strom_l3", "Strom L3 [A]", IR, 1012, "UINT16", 0.001, None, None, 255),
    ("leistung", "Ladeleistung [W]", HR, 1020, "UINT32", 1, None, None, 255),
    ("energie_gesamt", "Energie gesamt [kWh]", HR, 1036, "UINT32", 0.001, None, None, 255),
    ("ladedauer", "Ladedauer [s]", HR, 1508, "UINT32", 1, None, None, 255),
]

# Mennekes AMTRON Compact 2.0s (Unit-ID 50, Float32)
MENNEKES = [(n, l, HR, a, t, 1, None, None, 50) for n, l, a, t in [
    ("zustand", "Zustand (1 frei, 2–4 Fahrzeug verbunden, 5 lädt, 6 Fehler)", 0x0100, "UINT16"),
    ("strom_l1", "Strom L1 [A]", 0x0500, "FLOAT32"), ("strom_l2", "Strom L2 [A]", 0x0502, "FLOAT32"),
    ("strom_l3", "Strom L3 [A]", 0x0504, "FLOAT32"),
    ("spannung_l1", "Spannung L1 [V]", 0x0506, "FLOAT32"), ("spannung_l2", "Spannung L2 [V]", 0x0508, "FLOAT32"),
    ("spannung_l3", "Spannung L3 [V]", 0x050A, "FLOAT32"),
    ("leistung", "Ladeleistung [W]", 0x0512, "FLOAT32"),
    ("energie_ladung", "Energie aktuelle Ladung [kWh]", 0x0B02, "FLOAT32"),
    ("ladedauer", "Ladedauer [s]", 0x0B04, "UINT32"),
    ("energie_gesamt", "Energie gesamt [kWh]", 0x1000, "FLOAT32"),
]]

# --- Wechselrichter (Register aus Herstellerdoku; geprüft gegen quelloffene Umsetzungen, s. GERAETE.md) ---
# Huawei SUN2000 (Modbus Interface Definitions). Über SDongle/Smart Dongle meist Unit-ID 1, Port 502.
# Netz-/Akku-Werte nur mit Smart Meter (DTSU666-H) bzw. LUNA2000 vorhanden.
HUAWEI = [(n, l, HR, a, t, f, None, None, 1) for n, l, a, t, f in [
    ("pv_leistung", "PV-Eingangsleistung [W]", 32064, "INT32", 1),
    ("pv1_spannung", "PV1 Spannung [V]", 32016, "INT16", 0.1), ("pv1_strom", "PV1 Strom [A]", 32017, "INT16", 0.01),
    ("pv2_spannung", "PV2 Spannung [V]", 32018, "INT16", 0.1), ("pv2_strom", "PV2 Strom [A]", 32019, "INT16", 0.01),
    ("spannung_l1", "Spannung L1-N [V]", 32069, "UINT16", 0.1), ("spannung_l2", "Spannung L2-N [V]", 32070, "UINT16", 0.1),
    ("spannung_l3", "Spannung L3-N [V]", 32071, "UINT16", 0.1),
    ("strom_l1", "AC-Strom L1 [A]", 32072, "INT32", 0.001), ("strom_l2", "AC-Strom L2 [A]", 32074, "INT32", 0.001),
    ("strom_l3", "AC-Strom L3 [A]", 32076, "INT32", 0.001),
    ("ac_leistung", "AC-Leistung [W]", 32080, "INT32", 1), ("blindleistung", "Blindleistung [var]", 32082, "INT32", 1),
    ("leistungsfaktor", "Leistungsfaktor", 32084, "INT16", 0.001), ("frequenz", "Netzfrequenz [Hz]", 32085, "UINT16", 0.01),
    ("wirkungsgrad", "Wirkungsgrad [%]", 32086, "UINT16", 0.01), ("temperatur", "Innentemperatur [°C]", 32087, "INT16", 0.1),
    ("status", "Gerätestatus (0x0200 = 512 am Netz)", 32089, "UINT16", 1),
    ("ertrag_gesamt", "Gesamtertrag [kWh]", 32106, "UINT32", 0.01), ("ertrag_tag", "Tagesertrag [kWh]", 32114, "UINT32", 0.01),
    ("netz_leistung", "Netzleistung Smart Meter [W] (positiv = Einspeisung)", 37113, "INT32", 1),
    ("netz_einspeisung", "Einspeisung gesamt [kWh]", 37119, "INT32", 0.01),
    ("netz_bezug", "Bezug gesamt [kWh]", 37121, "INT32", 0.01),
    ("akku_soc", "Akku Ladestand [%]", 37760, "UINT16", 0.1),
    ("akku_leistung", "Akku-Leistung [W] (positiv = Laden)", 37765, "INT32", 1),
]]

# Kostal Plenticore / PLENTICORE plus / G3 (Kostal Modbus-TCP-Doku). Unit-ID 71, Port 1502.
# Werkseinstellung der Wortreihenfolge ist CDAB („little endian“), umstellbar im Wechselrichter.
KOSTAL = [(n, l, HR, a, "FLOAT32", 1, None, None, 71, {"byte_order": _CD}) for n, l, a in [
    ("dc_leistung", "DC-Leistung gesamt [W]", 100),
    ("hausverbrauch_akku", "Hausverbrauch aus Akku [W]", 106), ("hausverbrauch_netz", "Hausverbrauch aus Netz [W]", 108),
    ("hausverbrauch_pv", "Hausverbrauch aus PV [W]", 116), ("hausverbrauch_gesamt", "Hausverbrauch gesamt [Wh]", 118),
    ("frequenz", "Netzfrequenz [Hz]", 152),
    ("strom_l1", "AC-Strom L1 [A]", 154), ("leistung_l1", "AC-Leistung L1 [W]", 156), ("spannung_l1", "Spannung L1-N [V]", 158),
    ("strom_l2", "AC-Strom L2 [A]", 160), ("leistung_l2", "AC-Leistung L2 [W]", 162), ("spannung_l2", "Spannung L2-N [V]", 164),
    ("strom_l3", "AC-Strom L3 [A]", 166), ("leistung_l3", "AC-Leistung L3 [W]", 168), ("spannung_l3", "Spannung L3-N [V]", 170),
    ("ac_leistung", "AC-Leistung [W]", 172),
    ("akku_strom", "Akku-Strom [A] (positiv = Entladen)", 200), ("akku_soc", "Akku Ladestand [%]", 210),
    ("akku_temperatur", "Akku-Temperatur [°C]", 214), ("akku_spannung", "Akku-Spannung [V]", 216),
    ("netz_leistung", "Netzleistung Zähler [W] (positiv = Bezug)", 252),
    ("dc1_strom", "PV1 Strom [A]", 258), ("dc1_leistung", "PV1 Leistung [W]", 260), ("dc1_spannung", "PV1 Spannung [V]", 266),
    ("dc2_strom", "PV2 Strom [A]", 268), ("dc2_leistung", "PV2 Leistung [W]", 270), ("dc2_spannung", "PV2 Spannung [V]", 276),
    ("ertrag_gesamt", "Gesamtertrag [Wh]", 320), ("ertrag_tag", "Tagesertrag [Wh]", 322),
]]

# Victron GX (Cerbo GX, Venus OS), Dienst com.victronenergy.system, Unit-ID 100.
# Quelle: Victron „CCGX-Modbus-TCP-register-list“ (attributes.csv im Repo victronenergy/dbus_modbustcp).
VICTRON = [(n, l, IR, a, t, f, None, None, 100) for n, l, a, t, f in [
    ("pv_ac_ausgang_l1", "PV am AC-Ausgang L1 [W]", 808, "UINT16", 1),
    ("pv_ac_ausgang_l2", "PV am AC-Ausgang L2 [W]", 809, "UINT16", 1),
    ("pv_ac_ausgang_l3", "PV am AC-Ausgang L3 [W]", 810, "UINT16", 1),
    ("pv_ac_eingang_l1", "PV am AC-Eingang L1 [W]", 811, "UINT16", 1),
    ("pv_ac_eingang_l2", "PV am AC-Eingang L2 [W]", 812, "UINT16", 1),
    ("pv_ac_eingang_l3", "PV am AC-Eingang L3 [W]", 813, "UINT16", 1),
    ("verbrauch_l1", "Verbrauch L1 [W]", 817, "UINT16", 1), ("verbrauch_l2", "Verbrauch L2 [W]", 818, "UINT16", 1),
    ("verbrauch_l3", "Verbrauch L3 [W]", 819, "UINT16", 1),
    ("netz_l1", "Netzleistung L1 [W] (positiv = Bezug)", 820, "INT16", 1),
    ("netz_l2", "Netzleistung L2 [W] (positiv = Bezug)", 821, "INT16", 1),
    ("netz_l3", "Netzleistung L3 [W] (positiv = Bezug)", 822, "INT16", 1),
    ("akku_spannung", "Akku-Spannung [V]", 840, "UINT16", 0.1),
    ("akku_strom", "Akku-Strom [A] (positiv = Laden)", 841, "INT16", 0.1),
    ("akku_leistung", "Akku-Leistung [W] (positiv = Laden)", 842, "INT16", 1),
    ("akku_soc", "Akku Ladestand [%]", 843, "UINT16", 1),
    ("akku_zustand", "Akku-Zustand (0 Ruhe, 1 Laden, 2 Entladen)", 844, "UINT16", 1),
    ("pv_dc_leistung", "PV-Leistung DC (Laderegler) [W]", 850, "UINT16", 1),
]]

# Sungrow SH-Hybrid (RT/RS) – „Communication Protocol of Residential Hybrid Inverter“, Unit-ID 1.
# Doku zählt ab 1 (z. B. 5017), hier Protokoll-Adressen. 32-Bit-Werte: niederwertiges Wort zuerst.
SUNGROW = [(n, l, IR, a, t, f, None, None, 1, {"byte_order": _CD}) for n, l, a, t, f in [
    ("temperatur", "Innentemperatur [°C]", 5007, "INT16", 0.1),
    ("pv1_spannung", "PV1 Spannung [V]", 5010, "UINT16", 0.1), ("pv1_strom", "PV1 Strom [A]", 5011, "UINT16", 0.1),
    ("pv2_spannung", "PV2 Spannung [V]", 5012, "UINT16", 0.1), ("pv2_strom", "PV2 Strom [A]", 5013, "UINT16", 0.1),
    ("dc_leistung", "DC-Leistung gesamt [W]", 5016, "UINT32", 1),
    ("spannung_l1", "Spannung L1-N [V]", 5018, "UINT16", 0.1), ("spannung_l2", "Spannung L2-N [V]", 5019, "UINT16", 0.1),
    ("spannung_l3", "Spannung L3-N [V]", 5020, "UINT16", 0.1),
    ("leistungsfaktor", "Leistungsfaktor", 5034, "INT16", 0.001), ("frequenz", "Netzfrequenz [Hz]", 5241, "UINT16", 0.01),
    ("pv_ertrag_tag", "PV-Ertrag heute [kWh]", 13001, "UINT16", 0.1),
    ("pv_ertrag_gesamt", "PV-Ertrag gesamt [kWh]", 13002, "UINT32", 0.1),
    ("hausverbrauch", "Hausverbrauch [W]", 13007, "INT32", 1),
    ("einspeiseleistung", "Netzleistung [W] (positiv = Einspeisung)", 13009, "INT32", 1),
    ("akku_spannung", "Akku-Spannung [V]", 13019, "UINT16", 0.1),
    ("akku_soc", "Akku Ladestand [%]", 13022, "UINT16", 0.1),
    ("akku_temperatur", "Akku-Temperatur [°C]", 13024, "INT16", 0.1),
    ("ac_leistung", "AC-Leistung [W]", 13033, "INT32", 1),
    ("bezug_gesamt", "Bezug gesamt [kWh]", 13036, "UINT32", 0.1),
    ("akku_laden_gesamt", "Akku geladen gesamt [kWh]", 13040, "UINT32", 0.1),
    ("akku_entladen_gesamt", "Akku entladen gesamt [kWh]", 13026, "UINT32", 0.1),
    ("einspeisung_gesamt", "Einspeisung gesamt [kWh]", 13045, "UINT32", 0.1),
]]

# SolaX X1/X3 Hybrid G3/G4 (SolaX „Hybrid X1/X3 Modbus TCP/RTU“). Unit-ID 1, Input-Register,
# 32-Bit-Werte mit niederwertigem Wort zuerst. Spannung L1–L3 nur bei X3. Andere Generationen (G5/G6, X1-Mini) weichen ab.
SOLAX = [(n, l, IR, a, t, f, None, None, 1, {"byte_order": _CD}) for n, l, a, t, f in [
    ("pv1_spannung", "PV1 Spannung [V]", 0x03, "UINT16", 0.1), ("pv2_spannung", "PV2 Spannung [V]", 0x04, "UINT16", 0.1),
    ("pv1_strom", "PV1 Strom [A]", 0x05, "UINT16", 0.1), ("pv2_strom", "PV2 Strom [A]", 0x06, "UINT16", 0.1),
    ("pv1_leistung", "PV1 Leistung [W]", 0x0A, "UINT16", 1), ("pv2_leistung", "PV2 Leistung [W]", 0x0B, "UINT16", 1),
    ("akku_spannung", "Akku-Spannung [V]", 0x14, "INT16", 0.1),
    ("akku_strom", "Akku-Strom [A] (positiv = Laden)", 0x15, "INT16", 0.1),
    ("akku_leistung", "Akku-Leistung [W] (positiv = Laden)", 0x16, "INT16", 1),
    ("akku_soc", "Akku Ladestand [%]", 0x1C, "UINT16", 1),
    ("einspeiseleistung", "Netzleistung [W] (positiv = Einspeisung)", 0x46, "INT32", 1),
    ("einspeisung_gesamt", "Einspeisung gesamt [kWh]", 0x48, "UINT32", 0.01),
    ("bezug_gesamt", "Bezug gesamt [kWh]", 0x4A, "UINT32", 0.01),
    ("pv_ertrag_gesamt", "PV-Ertrag gesamt [kWh]", 0x94, "UINT32", 0.1),
    ("spannung_l1", "Spannung L1-N [V]", 0xCA, "UINT16", 0.1),
    ("spannung_l2", "Spannung L2-N [V]", 0xCB, "UINT16", 0.1),
    ("spannung_l3", "Spannung L3-N [V]", 0xCC, "UINT16", 0.1),
]]

# GoodWe ET/EH/BT/BH Hybrid (ARM-Protokoll, Holding-Register). Unit-ID 247, Port 502
# (nur mit LAN-Modul bzw. Firmware mit Modbus TCP; ältere WLAN-Sticks sprechen nur UDP 8899).
GOODWE = [(n, l, HR, a, t, f, None, None, 247) for n, l, a, t, f in [
    ("pv1_spannung", "PV1 Spannung [V]", 35103, "UINT16", 0.1), ("pv1_strom", "PV1 Strom [A]", 35104, "UINT16", 0.1),
    ("pv1_leistung", "PV1 Leistung [W]", 35105, "UINT32", 1),
    ("pv2_spannung", "PV2 Spannung [V]", 35107, "UINT16", 0.1), ("pv2_strom", "PV2 Strom [A]", 35108, "UINT16", 0.1),
    ("pv2_leistung", "PV2 Leistung [W]", 35109, "UINT32", 1),
    ("spannung_l1", "Spannung L1-N [V]", 35121, "UINT16", 0.1), ("strom_l1", "AC-Strom L1 [A]", 35122, "UINT16", 0.1),
    ("frequenz", "Netzfrequenz [Hz]", 35123, "UINT16", 0.01),
    ("spannung_l2", "Spannung L2-N [V]", 35126, "UINT16", 0.1), ("strom_l2", "AC-Strom L2 [A]", 35127, "UINT16", 0.1),
    ("spannung_l3", "Spannung L3-N [V]", 35131, "UINT16", 0.1), ("strom_l3", "AC-Strom L3 [A]", 35132, "UINT16", 0.1),
    ("ac_leistung", "AC-Leistung [W]", 35138, "INT16", 1),
    ("temperatur", "Kühlkörpertemperatur [°C]", 35176, "INT16", 0.1),
    ("akku_spannung", "Akku-Spannung [V]", 35180, "UINT16", 0.1),
    ("akku_leistung", "Akku-Leistung [W] (positiv = Entladen)", 35182, "INT32", 1),
    ("pv_ertrag_gesamt", "PV-Ertrag gesamt [kWh]", 35191, "UINT32", 0.1),
    ("pv_ertrag_tag", "PV-Ertrag heute [kWh]", 35193, "UINT32", 0.1),
    ("zaehler_leistung", "Netzleistung Zähler [W] (positiv = Einspeisung)", 36025, "INT32", 1),
    ("akku_soc", "Akku Ladestand [%]", 37007, "UINT16", 1),
]]

# Growatt MIN/MIC/MOD/SPH u. a. (Growatt „Modbus RTU Protocol“ V1.20/V1.24, Input-Register 0–124), Unit-ID 1.
# Meist RS485 (9600 Baud) über Modbus RTU. Einige neue TL-X(H)-Geräte liefern dieselben Werte ab Register 3000.
GROWATT = [(n, l, IR, a, t, f, None, None, 1) for n, l, a, t, f in [
    ("status", "Status (0 Warten, 1 Normal, 3 Fehler)", 0, "UINT16", 1),
    ("pv_leistung", "PV-Eingangsleistung [W]", 1, "UINT32", 0.1),
    ("pv1_spannung", "PV1 Spannung [V]", 3, "UINT16", 0.1), ("pv1_strom", "PV1 Strom [A]", 4, "UINT16", 0.1),
    ("pv1_leistung", "PV1 Leistung [W]", 5, "UINT32", 0.1),
    ("pv2_spannung", "PV2 Spannung [V]", 7, "UINT16", 0.1), ("pv2_strom", "PV2 Strom [A]", 8, "UINT16", 0.1),
    ("pv2_leistung", "PV2 Leistung [W]", 9, "UINT32", 0.1),
    ("ac_leistung", "AC-Leistung [W]", 35, "UINT32", 0.1), ("frequenz", "Netzfrequenz [Hz]", 37, "UINT16", 0.01),
    ("spannung_l1", "Spannung L1-N [V]", 38, "UINT16", 0.1), ("strom_l1", "AC-Strom L1 [A]", 39, "UINT16", 0.1),
    ("spannung_l2", "Spannung L2-N [V]", 42, "UINT16", 0.1), ("spannung_l3", "Spannung L3-N [V]", 46, "UINT16", 0.1),
    ("ertrag_tag", "Tagesertrag [kWh]", 53, "UINT32", 0.1), ("ertrag_gesamt", "Gesamtertrag [kWh]", 55, "UINT32", 0.1),
    ("pv_ertrag_gesamt", "PV-Ertrag gesamt [kWh]", 91, "UINT32", 0.1),
    ("temperatur", "Innentemperatur [°C]", 93, "INT16", 0.1),
]]

# --- Wärmepumpen (Register aus Herstellerdoku; geprüft gegen quelloffene Umsetzungen, s. GERAETE.md) ---
# Lambda EU-L (Lambda „Modbus Beschreibung und Protokoll“), Unit-ID 1, Port 502, Holding-Register.
# Adresse = Index·1000 + Subindex·100 + Nummer; hier jeweils das erste Modul (Wärmepumpe 1, Boiler 1, Heizkreis 1).
# Energiezähler INT32: Wortreihenfolge je nach Firmware, bei unplausiblen Werten „CDAB“ einstellen.
LAMBDA = [(n, l, HR, a, t, f, None, None, 1) for n, l, a, t, f in [
    ("aussentemperatur", "Außentemperatur [°C]", 2, "INT16", 0.1),
    ("aussentemperatur_mittel", "Außentemperatur Mittel 1 h [°C]", 3, "INT16", 0.1),
    ("em_leistung", "E-Manager: Überschuss bzw. Leistung [W]", 102, "INT16", 1),
    ("em_aufnahme", "E-Manager: Leistungsaufnahme aller Wärmepumpen [W]", 103, "INT16", 1),
    ("wp_fehlerzustand", "Fehlerzustand (0 keiner, 1 Meldung, 2 Warnung, 3 Alarm, 4 Störung)", 1000, "UINT16", 1),
    ("wp_fehlernummer", "Fehlernummer", 1001, "INT16", 1),
    ("wp_zustand", "Zustand (Code lt. Herstellerdoku)", 1002, "UINT16", 1),
    ("wp_betriebszustand", "Betriebszustand (Code lt. Herstellerdoku)", 1003, "UINT16", 1),
    ("vorlauf", "Vorlauftemperatur [°C]", 1004, "INT16", 0.01), ("ruecklauf", "Rücklauftemperatur [°C]", 1005, "INT16", 0.01),
    ("quelle_ein", "Quelle Eintritt [°C]", 1007, "INT16", 0.01), ("quelle_aus", "Quelle Austritt [°C]", 1008, "INT16", 0.01),
    ("verdichter", "Verdichterleistung [%]", 1010, "UINT16", 0.01),
    ("heizleistung", "Heizleistung [kW]", 1011, "INT16", 0.1),
    ("leistungsaufnahme", "Elektrische Leistung [W]", 1012, "INT16", 1),
    ("cop", "COP", 1013, "INT16", 0.01),
    ("energie_elektrisch", "Elektrische Energie gesamt [kWh]", 1020, "INT32", 0.001),
    ("energie_thermisch", "Wärmemenge gesamt [kWh]", 1022, "INT32", 0.001),
    ("ww_oben", "Warmwasser oben [°C]", 2002, "INT16", 0.1), ("ww_unten", "Warmwasser unten [°C]", 2003, "INT16", 0.1),
    ("puffer_oben", "Puffer oben [°C]", 3002, "INT16", 0.1), ("puffer_unten", "Puffer unten [°C]", 3003, "INT16", 0.1),
    ("hk1_vorlauf", "Heizkreis 1 Vorlauf [°C]", 5002, "INT16", 0.1),
    ("hk1_ruecklauf", "Heizkreis 1 Rücklauf [°C]", 5003, "INT16", 0.1),
    ("hk1_raum", "Heizkreis 1 Raumtemperatur [°C]", 5004, "INT16", 0.1),
]]

# iDM Navigator 2.0 (iDM „Modbus TCP Navigator 2.0“), Unit-ID 1, Port 502, Input-Register.
# FLOAT32 mit niederwertigem Wort zuerst. Modbus TCP muss im Navigator freigeschaltet sein.
IDM = [(n, l, IR, a, "FLOAT32", 1, None, None, 1, {"byte_order": _CD}) for n, l, a in [
    ("aussentemperatur", "Außentemperatur [°C]", 1000),
    ("aussentemperatur_mittel", "Außentemperatur gemittelt [°C]", 1002),
    ("waermespeicher", "Wärmespeicher [°C]", 1008),
    ("ww_oben", "Warmwasser oben [°C]", 1012), ("ww_unten", "Warmwasser unten [°C]", 1014),
    ("ww_zapf", "Warmwasser-Zapftemperatur [°C]", 1030),
    ("vorlauf", "Vorlauftemperatur [°C]", 1050), ("ruecklauf", "Rücklauftemperatur [°C]", 1052),
    ("heissgas", "Heißgastemperatur [°C]", 1054),
    ("quelle_ein", "Quelle Eintritt [°C]", 1056), ("quelle_aus", "Quelle Austritt [°C]", 1058),
    ("waermemenge_heizen", "Wärmemenge Heizen [kWh]", 1750), ("waermemenge_kuehlen", "Wärmemenge Kühlen [kWh]", 1752),
    ("waermemenge_ww", "Wärmemenge Warmwasser [kWh]", 1754),
    ("thermische_leistung", "Thermische Leistung [kW]", 1790),
    ("elektrische_leistung", "Elektrische Leistung [kW] (neuere Navigator-Software)", 4122),
]] + [
    ("stoerung", "Aktuelle Störungsnummer", IR, 1004, "UINT16", 1, None, None, 1),
    ("status_wp", "Status Wärmepumpe (Bitfeld)", IR, 1090, "UINT16", 1, None, None, 1),
]

# Stiebel Eltron mit WPM (WPM 3/3i/4) über ISG web/plus (Stiebel „ISG Modbus TCP/IP“), Unit-ID 1, Input-Register.
# Doku zählt ab 1 (z. B. 507), hier Protokoll-Adressen. 0x8000 = Wert nicht vorhanden.
# Gesamtzähler sind auf zwei Register verteilt: kWh-Anteil + MWh-Anteil (Summe = kWh + 1000 · MWh).
# Lüftungsgeräte (LWZ) haben eine andere Registerliste.
_STE = "0x8000"
STIEBEL = [(n, l, IR, a, t, f, None, _STE if t == "INT16" else None, 1) for n, l, a, t, f in [
    ("aussentemperatur", "Außentemperatur [°C]", 506, "INT16", 0.1),
    ("hk1_ist", "Heizkreis 1 Ist [°C]", 507, "INT16", 0.1), ("hk1_soll", "Heizkreis 1 Soll [°C]", 509, "INT16", 0.1),
    ("hk2_ist", "Heizkreis 2 Ist [°C]", 510, "INT16", 0.1), ("hk2_soll", "Heizkreis 2 Soll [°C]", 511, "INT16", 0.1),
    ("vorlauf_wp", "Vorlauf Wärmepumpe [°C]", 512, "INT16", 0.1),
    ("vorlauf", "Vorlauftemperatur [°C]", 514, "INT16", 0.1), ("ruecklauf", "Rücklauftemperatur [°C]", 515, "INT16", 0.1),
    ("puffer_ist", "Puffer Ist [°C]", 517, "INT16", 0.1), ("puffer_soll", "Puffer Soll [°C]", 518, "INT16", 0.1),
    ("druck", "Heizungsdruck [bar]", 519, "INT16", 0.01), ("volumenstrom", "Volumenstrom [l/min]", 520, "INT16", 0.01),
    ("ww_ist", "Warmwasser Ist [°C]", 521, "INT16", 0.1), ("ww_soll", "Warmwasser Soll [°C]", 522, "INT16", 0.1),
    ("quelle", "Quellentemperatur [°C]", 535, "INT16", 0.1), ("heissgas", "Heißgastemperatur [°C]", 538, "INT16", 0.1),
    ("wm_heizen_tag", "Wärmemenge Heizen heute [kWh]", 3500, "UINT16", 1),
    ("wm_heizen_kwh", "Wärmemenge Heizen gesamt, kWh-Anteil", 3501, "UINT16", 1),
    ("wm_heizen_mwh", "Wärmemenge Heizen gesamt, MWh-Anteil", 3502, "UINT16", 1),
    ("wm_ww_tag", "Wärmemenge Warmwasser heute [kWh]", 3503, "UINT16", 1),
    ("wm_ww_kwh", "Wärmemenge Warmwasser gesamt, kWh-Anteil", 3504, "UINT16", 1),
    ("wm_ww_mwh", "Wärmemenge Warmwasser gesamt, MWh-Anteil", 3505, "UINT16", 1),
    ("strom_heizen_tag", "Stromaufnahme Heizen heute [kWh]", 3510, "UINT16", 1),
    ("strom_heizen_kwh", "Stromaufnahme Heizen gesamt, kWh-Anteil", 3511, "UINT16", 1),
    ("strom_heizen_mwh", "Stromaufnahme Heizen gesamt, MWh-Anteil", 3512, "UINT16", 1),
    ("strom_ww_tag", "Stromaufnahme Warmwasser heute [kWh]", 3513, "UINT16", 1),
    ("strom_ww_kwh", "Stromaufnahme Warmwasser gesamt, kWh-Anteil", 3514, "UINT16", 1),
    ("strom_ww_mwh", "Stromaufnahme Warmwasser gesamt, MWh-Anteil", 3515, "UINT16", 1),
]]

# Nibe S-Serie (S1155/S1255/S1156/S1256/S320/S325/S330/S332, SMO S40) mit eingebautem Modbus TCP, Unit-ID 1.
# Register aus der Nibe-Registerliste (Export ModbusManager / Gerät), nur Werte, die bei allen genannten Modellen gleich sind.
NIBE_S = [(n, l, IR, a, t, f, None, None, 1) for n, l, a, t, f in [
    ("aussentemperatur", "Außentemperatur BT1 [°C]", 1, "INT16", 0.1),
    ("vorlauf", "Vorlauf BT2 [°C]", 5, "INT16", 0.1), ("ruecklauf", "Rücklauf BT3 [°C]", 7, "INT16", 0.1),
    ("ww_oben", "Warmwasser oben BT7 [°C]", 8, "INT16", 0.1), ("ww_ladung", "Warmwasser Ladung BT6 [°C]", 9, "INT16", 0.1),
    ("aussentemperatur_mittel", "Außentemperatur Mittel BT1 [°C]", 37, "INT16", 0.1),
    ("raum_hk1", "Raumtemperatur Heizkreis 1 BT50 [°C]", 116, "INT16", 0.1),
    ("zuheizer_leistung", "Leistung interner Zuheizer [kW]", 1027, "INT16", 0.01),
    ("prioritaet", "Priorität (10 Aus, 20 Warmwasser, 30 Heizen, 40 Pool, 60 Kühlen)", 1028, "UINT16", 1),
    ("alarm", "Alarmnummer", 1975, "INT16", 1),
]]

# --- Siemens SENTRON PAC (Messgeräte 7KM) ---
# Register aus den Siemens-Gerätehandbüchern (Anhang „Modbus“), Quellen je Modell siehe GERAETE.md.
# Der „Offset“ im Handbuch ist direkt die Protokoll-Adresse (Offset 65 = Register 65 auf dem Bus), ABCD, FC3 oder FC4.
# Ausnahme PAC5100/5200: eigene Gerätefamilie mit anderer Liste, siehe dort.
# Unit-ID bleibt leer (= wie Verbindung), weil sie am Bus frei vergeben wird (ab Werk 126 bei RS485).
def _pac(rows):
    """Zeilen (Name, Beschreibung, Offset, Typ[, Faktor]) in das Vorlagenformat bringen."""
    return [(r[0], r[1], HR, r[2], r[3], r[4] if len(r) > 4 else 1, None, None, None) for r in rows]


def _pac_phases(name, label, addr):
    """Drei FLOAT32-Werte L1–L3 hintereinander ab addr; {} in label steht für die Phase."""
    return [(f"{name}_l{i + 1}", label.format(f"L{i + 1}"), addr + 2 * i, "FLOAT32") for i in range(3)]


# Offset 1–35: bei allen PAC mit dieser Registerliste gleich
_PAC_BASE = (
    _pac_phases("spannung", "Spannung {}-N [V]", 1)
    + [("spannung_l12", "Spannung L1-L2 [V]", 7, "FLOAT32"), ("spannung_l23", "Spannung L2-L3 [V]", 9, "FLOAT32"),
       ("spannung_l31", "Spannung L3-L1 [V]", 11, "FLOAT32")]
    + _pac_phases("strom", "Strom {} [A]", 13)
    + _pac_phases("scheinleistung", "Scheinleistung {} [VA]", 19)
    + _pac_phases("leistung", "Wirkleistung {} [W]", 25)
    + _pac_phases("blindleistung", "Blindleistung {} [var]", 31))
# Offset 37–69: PAC2200, 3120, 3200, 3220, 4200 (nicht PAC3100)
_PAC_SUM = _pac_phases("leistungsfaktor", "Leistungsfaktor {}", 37) + [
    ("frequenz", "Frequenz [Hz]", 55, "FLOAT32"),
    ("spannung_ln_mittel", "Spannung L-N Mittelwert [V]", 57, "FLOAT32"),
    ("spannung_ll_mittel", "Spannung L-L Mittelwert [V]", 59, "FLOAT32"),
    ("strom_mittel", "Strom Mittelwert [A]", 61, "FLOAT32"),
    ("scheinleistung", "Scheinleistung gesamt [VA]", 63, "FLOAT32"),
    ("leistung", "Wirkleistung gesamt [W]", 65, "FLOAT32"),
    ("blindleistung", "Blindleistung gesamt [var]", 67, "FLOAT32"),
    ("leistungsfaktor", "Leistungsfaktor gesamt", 69, "FLOAT32"),
]
_PAC_THD = (_pac_phases("thd_spannung", "THD Spannung {} [%]", 43)
            + _pac_phases("thd_strom", "THD Strom {} [%]", 49))
_PAC_UNSYM = [("unsymmetrie_spannung", "Unsymmetrie Spannung [%]", 71, "FLOAT32"),
              ("unsymmetrie_strom", "Unsymmetrie Strom [%]", 73, "FLOAT32")]
_PAC_TARIF = [("tarif", "Aktiver Tarif (0 = Tarif 1, 1 = Tarif 2)", 211, "UINT32")]
_PAC_STUNDEN = [("betriebsstunden", "Betriebsstundenzähler [h]", 213, "UINT32", 1 / 3600)]
_PAC_PERIODE = [("leistung_periode_bezug", "Mittlere Wirkleistung Messperiode, Bezug [W]", 501, "FLOAT32"),
                ("leistung_periode_abgabe", "Mittlere Wirkleistung Messperiode, Abgabe [W]", 505, "FLOAT32")]
# Zähler: FLOAT64 in Wh/varh/VAh, hier in kWh/kvarh/kVAh
_PAC_ENERGIE = [(n, l, a, "FLOAT64", 0.001) for n, l, a in [
    ("bezug_t1", "Wirkenergie Bezug Tarif 1 [kWh]", 801), ("bezug_t2", "Wirkenergie Bezug Tarif 2 [kWh]", 805),
    ("abgabe_t1", "Wirkenergie Abgabe Tarif 1 [kWh]", 809), ("abgabe_t2", "Wirkenergie Abgabe Tarif 2 [kWh]", 813),
    ("blind_bezug_t1", "Blindenergie Bezug Tarif 1 [kvarh]", 817),
    ("blind_bezug_t2", "Blindenergie Bezug Tarif 2 [kvarh]", 821),
    ("blind_abgabe_t1", "Blindenergie Abgabe Tarif 1 [kvarh]", 825),
    ("blind_abgabe_t2", "Blindenergie Abgabe Tarif 2 [kvarh]", 829),
    ("schein_t1", "Scheinenergie Tarif 1 [kVAh]", 833), ("schein_t2", "Scheinenergie Tarif 2 [kVAh]", 837),
]]
# Zähler je Phase (40 Register Abstand), nur PAC2200/3120/3220
_PAC_ENERGIE_PH = [(f"{n}_l{i + 1}", f"Wirkenergie L{i + 1} {l} [kWh]", a + 40 * i, "FLOAT64", 0.001)
                   for i in range(3) for n, l, a in [
                       ("bezug_t1", "Bezug Tarif 1", 841), ("bezug_t2", "Bezug Tarif 2", 845),
                       ("abgabe_t1", "Abgabe Tarif 1", 849), ("abgabe_t2", "Abgabe Tarif 2", 853)]]
# PAC3100/PAC1020: je ein Zähler; ob Bezug, Abgabe oder Saldo, wird am Gerät eingestellt
_PAC_ENERGIE_1 = [
    ("energie", "Wirkenergie (Bezug, Abgabe oder Saldo, je nach Geräteeinstellung) [kWh]", 801, "FLOAT64", 0.001),
    ("blindenergie", "Blindenergie (Bezug, Abgabe oder Saldo, je nach Geräteeinstellung) [kvarh]", 805, "FLOAT64", 0.001)]

# PAC2200/PAC2200CLP: keine THD-Werte, auf Offset 71 liegt der Neutralleiterstrom statt der Unsymmetrie
PAC2200 = _pac(_PAC_BASE + _PAC_SUM + [("strom_n", "Neutralleiterstrom [A]", 71, "FLOAT32")]
               + _PAC_TARIF + _PAC_PERIODE + _PAC_ENERGIE + _PAC_ENERGIE_PH)
PAC3200 = _pac(_PAC_BASE + _PAC_SUM + _PAC_THD + _PAC_UNSYM + _PAC_TARIF + _PAC_STUNDEN + _PAC_PERIODE + _PAC_ENERGIE)
PAC3220 = _pac(_PAC_BASE + _PAC_SUM + _PAC_THD + _PAC_UNSYM + _PAC_TARIF + _PAC_STUNDEN
               + [("strom_n", "Neutralleiterstrom [A]", 223, "FLOAT32")] + _PAC_PERIODE + _PAC_ENERGIE + _PAC_ENERGIE_PH)
# PAC4200: Offset 49–53 reserviert, THD je Phase und Neutralleiterstrom stehen weiter hinten
PAC4200 = _pac(_PAC_BASE + _PAC_SUM + _PAC_UNSYM + _PAC_TARIF + _PAC_STUNDEN
               + _pac_phases("cos_phi", "cos φ {}", 243)
               + _pac_phases("thd_spannung", "THD Spannung {} [%]", 261) + _pac_phases("thd_strom", "THD Strom {} [%]", 267)
               + [("strom_n", "Neutralleiterstrom [A]", 295, "FLOAT32")] + _PAC_ENERGIE)
# PAC4220: wie PAC4200, aber ohne Blindleistung Qn auf 31–35/67 (stattdessen Qtot) und mit Zählern je Phase
PAC4220 = _pac([r for r in _PAC_BASE + _PAC_SUM if r[2] not in (31, 33, 35, 67)]
               + _PAC_UNSYM + _PAC_TARIF + _PAC_STUNDEN + _pac_phases("cos_phi", "cos φ {}", 243)
               + _pac_phases("thd_spannung", "THD Spannung {} [%]", 261) + _pac_phases("thd_strom", "THD Strom {} [%]", 267)
               + _pac_phases("blindleistung", "Blindleistung Qtot {} [var]", 279)
               + [("strom_n", "Neutralleiterstrom [A]", 295, "FLOAT32"),
                  ("blindleistung", "Blindleistung Qtot gesamt [var]", 297, "FLOAT32")]
               + _PAC_PERIODE + _PAC_ENERGIE + _PAC_ENERGIE_PH)
PAC3100 = _pac(_PAC_BASE + [
    ("strom_n", "Neutralleiterstrom [A]", 37, "FLOAT32"), ("frequenz", "Frequenz [Hz]", 39, "FLOAT32"),
    ("scheinleistung", "Scheinleistung gesamt [VA]", 47, "FLOAT32"), ("leistung", "Wirkleistung gesamt [W]", 49, "FLOAT32"),
    ("blindleistung", "Blindleistung gesamt [var]", 51, "FLOAT32"),
    ("leistungsfaktor", "Leistungsfaktor gesamt", 53, "FLOAT32")] + _PAC_PERIODE + _PAC_ENERGIE_1)
# PAC1020: ohne Scheinleistung, deshalb ab Offset 19 anders belegt
PAC1020 = _pac([r for r in _PAC_BASE if r[2] < 19]
               + _pac_phases("leistung", "Wirkleistung {} [W]", 19) + _pac_phases("blindleistung", "Blindleistung {} [var]", 25)
               + _pac_phases("leistungsfaktor", "Leistungsfaktor {}", 31) + [
    ("strom_n", "Neutralleiterstrom [A]", 37, "FLOAT32"), ("frequenz", "Frequenz [Hz]", 39, "FLOAT32"),
    ("leistung", "Wirkleistung gesamt [W]", 41, "FLOAT32"), ("blindleistung", "Blindleistung gesamt [var]", 43, "FLOAT32"),
    ("leistungsfaktor", "Leistungsfaktor gesamt", 45, "FLOAT32")] + _PAC_ENERGIE_1)

# PAC5100/PAC5200 („SENTRON PAC5100/5200 Communication Manual“): Das Handbuch nennt Registernummern ab 1,
# auf dem Bus gilt Nummer − 1. Energie liefert das Gerät nur als Impulse: kWh = Impulse × Energie je Impuls / 1000.
PAC5100 = _pac([(n, l, reg - 1, t) for n, l, reg, t in
    _pac_phases("spannung", "Spannung {}-N [V]", 201) + [("spannung_n", "Spannung Neutralleiter [V]", 207, "FLOAT32")]
    + _pac_phases("strom", "Strom {} [A]", 209) + [
        ("strom_n", "Neutralleiterstrom [A]", 215, "FLOAT32"),
        ("spannung_l12", "Spannung L1-L2 [V]", 217, "FLOAT32"), ("spannung_l23", "Spannung L2-L3 [V]", 219, "FLOAT32"),
        ("spannung_l31", "Spannung L3-L1 [V]", 221, "FLOAT32"),
        ("spannung_ln_mittel", "Spannung L-N Mittelwert [V]", 223, "FLOAT32"),
        ("strom_mittel", "Strom Mittelwert [A]", 225, "FLOAT32")]
    + _pac_phases("leistung", "Wirkleistung {} [W]", 227) + [("leistung", "Wirkleistung gesamt [W]", 233, "FLOAT32")]
    + _pac_phases("blindleistung", "Blindleistung {} [var]", 235)
    + [("blindleistung", "Blindleistung gesamt [var]", 241, "FLOAT32")]
    + _pac_phases("scheinleistung", "Scheinleistung {} [VA]", 243)
    + [("scheinleistung", "Scheinleistung gesamt [VA]", 249, "FLOAT32")]
    + _pac_phases("cos_phi", "cos φ {}", 251) + [("cos_phi", "cos φ gesamt", 257, "FLOAT32")]
    + _pac_phases("leistungsfaktor", "Leistungsfaktor {}", 259)
    + [("leistungsfaktor", "Leistungsfaktor gesamt", 265, "FLOAT32"), ("frequenz", "Frequenz [Hz]", 275, "FLOAT32"),
       ("unsymmetrie_spannung", "Unsymmetrie Spannung [%]", 277, "FLOAT32"),
       ("unsymmetrie_strom", "Unsymmetrie Strom [%]", 279, "FLOAT32"),
       ("energie_je_impuls", "Energie je Zählimpuls [Wh]", 801, "FLOAT32"),
       ("impulse_bezug", "Zählimpulse Wirkenergie Bezug", 813, "INT32"),
       ("impulse_abgabe", "Zählimpulse Wirkenergie Abgabe", 821, "INT32")]])

# 7KT PAC1600 (Zähler 7KT16xx, RS485): Ganzzahlen mit Faktor. Auf dem Bus gilt Handbuch-Adresse − 1 (das Handbuch
# lässt es mit „kann um ±1 abweichen“ offen, am 7KT1666 im Projekt ioBroker.siemens-power am Gerät ermittelt).
def _pac1600(rows):
    """Zeilen (Name, Beschreibung, Handbuch-Adresse, Typ, Faktor) in das Vorlagenformat bringen."""
    return _pac([(n, l, a - 1, t, f) for n, l, a, t, f in rows])


def _pac1600_3ph(freq_factor):
    """Momentanwerte der dreiphasigen Zähler; nur der Faktor der Frequenz unterscheidet sich."""
    def ph(name, label, addr, dtype, f):
        return [(*r[:3], dtype, f) for r in _pac_phases(name, label, addr)]
    return (ph("spannung", "Spannung {}-N [V]", 0x02, "UINT32", 0.01) + ph("strom", "Strom {} [A]", 0x08, "UINT32", 0.0001)
            + [("spannung_l12", "Spannung L1-L2 [V]", 0x0E, "UINT32", 0.01),
               ("spannung_l23", "Spannung L2-L3 [V]", 0x10, "UINT32", 0.01),
               ("spannung_l31", "Spannung L3-L1 [V]", 0x12, "UINT32", 0.01)]
            + ph("leistung", "Wirkleistung {} [W]", 0x14, "INT32", 0.01)
            + ph("blindleistung", "Blindleistung {} [var]", 0x1A, "INT32", 0.01)
            + ph("scheinleistung", "Scheinleistung {} [VA]", 0x20, "UINT32", 0.01)
            + ph("leistungsfaktor", "Leistungsfaktor {}", 0x26, "INT32", 0.0001)
            + [("frequenz", "Frequenz [Hz]", 0x32, "UINT32", freq_factor),
               ("spannung_ln_mittel", "Spannung L-N Mittelwert [V]", 0x34, "UINT32", 0.01),
               ("spannung_ll_mittel", "Spannung L-L Mittelwert [V]", 0x36, "UINT32", 0.01),
               # Handbuch: „Average active power“; ob Summe oder Mittel der Phasen, ist dort nicht erklärt
               ("leistung", "Wirkleistung System (laut Handbuch „Average“, mit Display vergleichen) [W]", 0x3A, "INT32", 0.01),
               ("blindleistung", "Blindleistung System (laut Handbuch „Average“) [var]", 0x3C, "INT32", 0.01),
               ("scheinleistung", "Scheinleistung System (laut Handbuch „Average“) [VA]", 0x3E, "UINT32", 0.01),
               ("leistungsfaktor", "Leistungsfaktor System (laut Handbuch „Average“)", 0x40, "INT32", 0.0001)])


PAC1600_1PH = _pac1600([
    ("spannung_l1", "Spannung [V]", 0x02, "UINT32", 0.01), ("strom_l1", "Strom [A]", 0x08, "UINT32", 0.001),
    ("leistung", "Wirkleistung [W]", 0x14, "INT32", 10), ("blindleistung", "Blindleistung [var]", 0x1A, "INT32", 10),
    ("leistungsfaktor", "Leistungsfaktor", 0x26, "INT32", 0.01), ("frequenz", "Frequenz [Hz]", 0x32, "INT32", 0.1),
    ("energie", "Wirkenergie gesamt [kWh]", 0x1A20, "UINT32", 0.001),
    ("blindenergie", "Blindenergie gesamt [kvarh]", 0x1A24, "UINT32", 0.001),
    ("betriebsstunden", "Betriebsstundenzähler [h]", 0x1E00, "UINT32", 1 / 3600)])
PAC1600_5A = _pac1600(_pac1600_3ph(0.001) + [
    ("strom_mittel", "Strom Mittelwert [A]", 0x38, "UINT32", 0.0001),
    ("unsymmetrie_spannung", "Unsymmetrie Spannung L-N [%]", 0x44, "UINT32", 0.01),
    ("unsymmetrie_strom", "Unsymmetrie Strom [%]", 0x46, "UINT32", 0.01),
    ("strom_n", "Neutralleiterstrom [A]", 0x48, "UINT32", 0.0001),
    ("bezug", "Wirkenergie Bezug gesamt [kWh]", 0x1B20, "UINT64", 0.01),      # Rohwert in 10 Wh
    ("abgabe", "Wirkenergie Abgabe gesamt [kWh]", 0x1B24, "UINT64", 0.01),
    ("blind_bezug", "Blindenergie Bezug gesamt [kvarh]", 0x1B28, "UINT64", 0.01),
    ("blind_abgabe", "Blindenergie Abgabe gesamt [kvarh]", 0x1B2C, "UINT64", 0.01),
    ("schein", "Scheinenergie gesamt [kVAh]", 0x1B30, "UINT64", 0.01)])
PAC1600_80A = _pac1600(_pac1600_3ph(0.01) + [
    ("bezug", "Wirkenergie Bezug gesamt [kWh]", 0x1A20, "UINT32", 0.001),
    ("abgabe", "Wirkenergie Abgabe gesamt [kWh]", 0x1A22, "UINT32", 0.001),
    ("blind_bezug", "Blindenergie Bezug gesamt [kvarh]", 0x1A24, "UINT32", 0.001),
    ("blind_abgabe", "Blindenergie Abgabe gesamt [kvarh]", 0x1A26, "UINT32", 0.001)]
    + [(f"{n}_l{i + 1}", f"Wirkenergie L{i + 1} {l} [kWh]", a + 20 * i, "UINT32", 0.001)
       for i in range(3) for n, l, a in [("bezug", "Bezug", 0x1A34), ("abgabe", "Abgabe", 0x1A36)]])

TEMPLATES = {
    "SMA Wechselrichter (Unit-ID 3)": SMA,
    "Fronius (SunSpec Float)": FRONIUS,
    "SolarEdge / SunSpec Int+SF": SUNSPEC_INT,
    "Fronius Smart Meter (über Wechselrichter, Unit-ID 200)": FRONIUS_METER,
    "Eastron SDM630/SDM120/SDM72 Zähler": SDM,
    "KEBA P30 x-Serie / P40 Wallbox (Unit-ID 255)": KEBA,
    "Alfen Eve Wallbox (Unit-ID 1)": ALFEN,
    "Phoenix Contact / Wallbe Wallbox (Unit-ID 255)": PHOENIX,
    "Webasto Unite / Vestel EVC04 Wallbox (Unit-ID 255)": VESTEL,
    "Webasto Next Wallbox (Unit-ID 255)": WEBASTO_NEXT,
    "Mennekes AMTRON Compact 2.0s Wallbox (Unit-ID 50)": MENNEKES,
    "Huawei SUN2000 Wechselrichter (Unit-ID 1)": HUAWEI,
    "Kostal Plenticore Wechselrichter (Unit-ID 71, Port 1502)": KOSTAL,
    "Victron GX System (Unit-ID 100)": VICTRON,
    "Sungrow SH Hybrid-Wechselrichter (Unit-ID 1)": SUNGROW,
    "SolaX X1/X3 Hybrid G3/G4 (Unit-ID 1)": SOLAX,
    "GoodWe ET/EH/BT/BH Hybrid (Unit-ID 247)": GOODWE,
    "Growatt Wechselrichter (Protokoll V1.24, Unit-ID 1)": GROWATT,
    "Lambda Wärmepumpe EU-L (Unit-ID 1)": LAMBDA,
    "iDM Wärmepumpe Navigator 2.0 (Unit-ID 1)": IDM,
    "Stiebel Eltron Wärmepumpe WPM über ISG (Unit-ID 1)": STIEBEL,
    "Nibe Wärmepumpe S-Serie (Unit-ID 1)": NIBE_S,
    "Siemens SENTRON PAC2200 / PAC2200CLP": PAC2200,
    "Siemens SENTRON PAC3200 / PAC3200T": PAC3200,
    "Siemens SENTRON PAC3120 / PAC3220": PAC3220,
    "Siemens SENTRON PAC4200": PAC4200,
    "Siemens SENTRON PAC4220": PAC4220,
    "Siemens SENTRON PAC5100 / PAC5200": PAC5100,
    "Siemens SENTRON PAC3100 (RS485)": PAC3100,
    "Siemens SENTRON PAC1020 (RS485)": PAC1020,
    "Siemens SENTRON PAC1600 7KT1651/7KT1652 (RS485)": PAC1600_1PH,
    "Siemens SENTRON PAC1600 7KT1661/7KT1662 (RS485)": PAC1600_5A,
    "Siemens SENTRON PAC1600 7KT1665/7KT1666 (RS485)": PAC1600_80A,
}
#: Geräte, die weniger Register je Anfrage liefern als sonst üblich
MAX_REGS = {n: 32 for n in TEMPLATES if "PAC1600" in n}
NONE = "keine"


def browse_items(name: str, address_base: str):
    if not name or name == NONE:
        raise ValueError("Modbus-Geräte können nicht durchsucht werden. Bitte in der Verbindung eine Gerätevorlage wählen.")
    rows = TEMPLATES.get(name)
    if rows is None:
        raise ValueError(f"Unbekannte Vorlage {name}")
    off = 1 if address_base == "1-basiert" else 0
    items = []
    for row in rows:
        n, label, rtype, addr, dtype, scale, sf, invalid, unit = row[:9]
        extra = row[9] if len(row) > 9 else {}
        params = {"register_type": rtype, "address": addr + off, "datatype": dtype, **extra}
        if sf is not None:
            params["sf_address"] = sf + off
        if invalid:
            params["invalid"] = invalid
        if unit:
            params["unit_id"] = unit
        info = f"{dtype} @ {addr + off}" + (f" × {scale:g}" if scale != 1 else "") + (" + SF" if sf else "")
        items.append({"name": n, "label": label, "info": info, "params": params, "scale": scale})
    return items

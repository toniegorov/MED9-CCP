@'
import time
from canbus_fixed import CANBUS, CAN_MESSAGE

CRO, DTO, ST = 0x7C3, 0x7C4, 0x12ED
DLL = r"C:\Windows\SysWOW64\op20pt32.dll"
TO = 2.2

ADDR = 0x005CF326
EXT  = 0x00
LEN  = 0x20

def hx(x): return " ".join(f"{b:02X}" for b in x)
def pad8(p): return (list(p) + [0]*8)[:8]
def ok(d): return d and d[0] == 0xFF and d[1] == 0x00

def drain(bus, sec=0.10):
    t0 = time.monotonic(); n = 0
    while time.monotonic() - t0 < sec:
        if bus.can_recv(0.21) is not None:
            n += 1
    return n

def txrx_strict(bus, payload, label):
    f = pad8(payload)
    ctr = f[1]
    print(f"\n--- {label} ---")
    print(f"TX {CRO:03X} [8] {hx(f)}")
    t0 = time.monotonic()
    bus.can_send(CAN_MESSAGE(CRO, f))

    while time.monotonic() - t0 < TO:
        m = bus.can_recv(0.05)
        d = list(m.data)
        d = pad8(d)
        print(f"RX {m.id:03X} [8] {hx(d)}")

        return d

    print(f"RX TIMEOUT (>{TO}s)")
    return None

bus = CANBUS(dll_path=DLL, txid=CRO, rxid=DTO)
ctr = 1

try:
    print(f"RX-Queue geleert: {drain(bus)} Frame(s)")

    txrx_strict(bus, [0x05, ctr, ST & 0xFF, (ST >> 8) & 0xFF, 0,0,0,0], "TEST"); ctr += 1

    r = txrx_strict(bus, [0x01, ctr, ST & 0xFF, (ST >> 8) & 0xFF, 0,0,0,0], "CONNECT"); ctr += 1
    #if not ok(r): raise SystemExit("CONNECT fehlgeschlagen")

    out = bytearray()
    print("\nRESULT HEX:")
    print(out)
    print(f"RESULT LEN: {len(out)} Bytes")

    txrx_strict(bus, [0x07, ctr, 0x00, 0x00, ST & 0xFF, (ST >> 8) & 0xFF, 0,0], "DISCONNECT")

finally:
    try: bus.disconnect()
    except: pass
'@ | py -3.13-32 -
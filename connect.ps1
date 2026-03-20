@'

import time
from canbus_fixed import CANBUS, CAN_MESSAGE

CRO, DTO, ST = 0x7C3, 0x7C4, 0x12ED
DLL = r"C:\Windows\SysWOW64\op20pt32.dll"
TO = 1.2

# Upload-Ziel (anpassen bei Bedarf)
ADDR = 0x005CF326
EXT  = 0x00
LEN  = 0x20  # 32 Bytes

def hx(x): return " ".join(f"{b:02X}" for b in x)
def pad8(p): return (list(p) + [0]*8)[:8]
def ok(d): return d and d[0] == 0xFF and d[1] == 0x00

def drain(bus, sec=0.10):
    t0 = time.monotonic(); n = 0
    while time.monotonic() - t0 < sec:
        if bus.can_recv(0.01) is not None:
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
        if m is None:
            continue
        d = list(m.data)
        if m.id != DTO or len(d) < 3 or d[2] != ctr:
            continue
        d = pad8(d)
        print(f"RX {DTO:03X} [8] {hx(d)} ({(time.monotonic()-t0)*1000:.1f}ms)")
        return d

    print(f"RX TIMEOUT (>{TO}s)")
    return None

bus = CANBUS(dll_path=DLL, txid=CRO, rxid=DTO)
ctr = 1

try:
    print(f"RX-Queue geleert: {drain(bus)} Frame(s)")

    txrx_strict(bus, [0x05, ctr, ST & 0xFF, (ST >> 8) & 0xFF, 0,0,0,0], "TEST"); ctr += 1

    r = txrx_strict(bus, [0x01, ctr, ST & 0xFF, (ST >> 8) & 0xFF, 0,0,0,0], "CONNECT"); ctr += 1
    if not ok(r): raise SystemExit("CONNECT fehlgeschlagen")

    r = txrx_strict(bus, [0x1B, ctr, 0x02, 0x01, 0,0,0,0], "GET_CCP_VERSION"); ctr += 1
    if ok(r): print(f"CCP-Version: {r[3]}.{r[4]}")

    r = txrx_strict(bus, [0x17, ctr, 0,0,0,0,0,0], "EXCHANGE_ID"); ctr += 1
    if ok(r): print(f"PROT_MASK: 0x{r[6]:02X}")

    r = txrx_strict(bus, [0x02, ctr, 0x00, EXT, (ADDR>>24)&0xFF, (ADDR>>16)&0xFF, (ADDR>>8)&0xFF, ADDR&0xFF],
                    f"SET_MTA 0x{ADDR:08X} EXT=0x{EXT:02X}")
    ctr += 1
    if not ok(r): raise SystemExit("SET_MTA fehlgeschlagen")

    out = bytearray()
    while len(out) < LEN:
        n = min(4, LEN - len(out))
        r = txrx_strict(bus, [0x04, ctr, n, 0,0,0,0,0], f"UPLOAD +0x{len(out):02X} ({n}B)")
        ctr += 1
        if not ok(r): raise SystemExit("UPLOAD fehlgeschlagen")
        out.extend(r[3:3+n])

    print("\nRESULT HEX:")
    print(out.hex().upper())
    print(f"RESULT LEN: {len(out)} Bytes")

    txrx_strict(bus, [0x07, ctr, 0x00, 0x00, ST & 0xFF, (ST >> 8) & 0xFF, 0,0], "DISCONNECT")

finally:
    try: bus.disconnect()
    except: pass
'@ | py -3.12-32 -
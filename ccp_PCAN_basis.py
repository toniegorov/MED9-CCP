#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
CCP basis program via PCAN (python-can backend).
- CONNECT
- GET_CCP_VERSION
- EXCHANGE_ID
- GET_ACTIVE_CAL_PAGE (optional)
- optional UPLOAD (e.g. LDRXN)
- DISCONNECT

Example:
  py -3.12-32 .\ccp_PCAN_basis.py --channel PCAN_USBBUS1 --bitrate 500000 --upload-addr 0x005CF326 --upload-len 0x20
"""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass
from typing import List, Optional

import can


RC_DESC = {
    0x00: "ACK",
    0x01: "DAQ processor overload",
    0x10: "command processor busy",
    0x11: "DAQ processor busy",
    0x12: "internal timeout",
    0x18: "key request",
    0x19: "session status request",
    0x20: "cold start request",
    0x21: "cal. data init. request",
    0x22: "DAQ list init. request",
    0x23: "code update request",
    0x30: "unknown command",
    0x31: "command syntax",
    0x32: "parameter(s) out of range",
    0x33: "access denied",
    0x34: "overload",
    0x35: "access locked",
    0x36: "resource/function not available",
}


def hx(data: List[int]) -> str:
    return " ".join(f"{b:02X}" for b in data)


def pad8(payload: List[int]) -> List[int]:
    return (list(payload) + [0] * 8)[:8]


def ok(dto: Optional[List[int]]) -> bool:
    return bool(dto and len(dto) >= 2 and dto[0] == 0xFF and dto[1] == 0x00)


@dataclass
class CanMsg:
    can_id: int
    data: List[int]


class PcanBus:
    def __init__(self, channel: str, bitrate: int):
        self.bus = can.interface.Bus(interface="pcan", channel=channel, bitrate=bitrate)

    def send(self, msg: CanMsg) -> None:
        m = can.Message(arbitration_id=msg.can_id, data=bytes(msg.data), is_extended_id=False)
        self.bus.send(m, timeout=1.0)

    def recv(self, timeout: float) -> Optional[CanMsg]:
        m = self.bus.recv(timeout)
        if m is None:
            return None
        return CanMsg(int(m.arbitration_id), list(m.data))

    def close(self) -> None:
        self.bus.shutdown()


def drain_rx(bus: PcanBus, drain_time_s: float = 0.10) -> int:
    start = time.monotonic()
    n = 0
    while time.monotonic() - start < drain_time_s:
        m = bus.recv(0.01)
        if m is not None:
            n += 1
    return n


def txrx_strict(
    bus: PcanBus,
    cro_id: int,
    dto_id: int,
    payload: List[int],
    timeout_s: float,
    label: str,
    verbose_skip: bool,
) -> Optional[List[int]]:
    frame = pad8(payload)
    expect_ctr = frame[1]

    print(f"\n--- {label} ---")
    print(f"TX {cro_id:03X} [8] {hx(frame)}")

    t0 = time.monotonic()
    bus.send(CanMsg(cro_id, frame))

    while (time.monotonic() - t0) < timeout_s:
        m = bus.recv(0.05)
        if m is None:
            continue

        d = list(m.data)
        dt_ms = (time.monotonic() - t0) * 1000.0

        if m.can_id != dto_id:
            if verbose_skip:
                print(f"RX SKIP {m.can_id:03X} [{len(d)}] {hx(d)}")
            continue

        if len(d) < 3:
            if verbose_skip:
                print(f"RX SKIP {m.can_id:03X} [{len(d)}] {hx(d)}  # short frame")
            continue

        if d[2] != expect_ctr:
            if verbose_skip:
                print(
                    f"RX SKIP {m.can_id:03X} [{len(d)}] {hx(d)}"
                    f"  # CTR {d[2]:02X} != {expect_ctr:02X}"
                )
            continue

        if len(d) < 8:
            d = pad8(d)

        rc_text = RC_DESC.get(d[1], "unknown")
        print(f"RX {dto_id:03X} [8] {hx(d)} ({dt_ms:.1f}ms)  # RC={d[1]:02X} {rc_text}")
        return d

    print(f"RX TIMEOUT (>{timeout_s:.2f}s)")
    return None


def upload_block(
    bus: PcanBus,
    cro_id: int,
    dto_id: int,
    timeout_s: float,
    verbose_skip: bool,
    ctr: int,
    addr: int,
    ext: int,
    length: int,
) -> tuple[int, Optional[bytes]]:
    dto = txrx_strict(
        bus,
        cro_id,
        dto_id,
        [0x02, ctr, 0x00, ext & 0xFF, (addr >> 24) & 0xFF, (addr >> 16) & 0xFF, (addr >> 8) & 0xFF, addr & 0xFF],
        timeout_s,
        f"SET_MTA 0x{addr:08X} EXT=0x{ext:02X}",
        verbose_skip,
    )
    ctr = (ctr + 1) & 0xFF
    if not ok(dto):
        return ctr, None

    out = bytearray()
    remaining = length
    while remaining > 0:
        n = 4 if remaining >= 4 else remaining
        dto = txrx_strict(
            bus,
            cro_id,
            dto_id,
            [0x04, ctr, n, 0, 0, 0, 0, 0],
            timeout_s,
            f"UPLOAD +0x{len(out):02X} ({n}B)",
            verbose_skip,
        )
        ctr = (ctr + 1) & 0xFF
        if not ok(dto):
            return ctr, None
        out.extend(dto[3 : 3 + n])
        remaining -= n

    return ctr, bytes(out)


def main() -> int:
    ap = argparse.ArgumentParser(description="CCP/PCAN basis script")
    ap.add_argument("--channel", default="PCAN_USBBUS1", help="PCAN channel (e.g. PCAN_USBBUS1)")
    ap.add_argument("--bitrate", type=int, default=500000)
    ap.add_argument("--cro", default="0x7C3")
    ap.add_argument("--dto", default="0x7C4")
    ap.add_argument("--station", default="0x12ED")
    ap.add_argument("--timeout", type=float, default=1.2)
    ap.add_argument("--no-test", action="store_true", help="skip TEST (0x05)")
    ap.add_argument("--no-cal-page", action="store_true", help="skip GET_ACTIVE_CAL_PAGE (0x09)")
    ap.add_argument("--skip-verbose", action="store_true", help="hide RX SKIP lines")
    ap.add_argument("--upload-addr", default="", help="optional upload start address, e.g. 0x005CF326")
    ap.add_argument("--upload-ext", default="0x00", help="upload address extension")
    ap.add_argument("--upload-len", default="0x00", help="upload length in bytes (e.g. 0x20)")
    args = ap.parse_args()

    cro_id = int(args.cro, 0)
    dto_id = int(args.dto, 0)
    station = int(args.station, 0)
    upload_len = int(args.upload_len, 0)
    upload_ext = int(args.upload_ext, 0)
    do_upload = bool(args.upload_addr and upload_len > 0)
    upload_addr = int(args.upload_addr, 0) if do_upload else 0

    print("=" * 70)
    print("CCP PCAN BASIS")
    print("=" * 70)
    print(f"CHANNEL   : {args.channel}")
    print(f"BITRATE   : {args.bitrate}")
    print(f"CRO/DTO   : 0x{cro_id:03X} / 0x{dto_id:03X}")
    print(f"STATION   : 0x{station:04X}")
    print(f"TIMEOUT   : {args.timeout:.2f}s")
    if do_upload:
        print(f"UPLOAD    : addr=0x{upload_addr:08X}, ext=0x{upload_ext:02X}, len={upload_len}")

    bus = PcanBus(args.channel, args.bitrate)
    ctr = 1

    try:
        dropped = drain_rx(bus, 0.10)
        if dropped:
            print(f"RX queue drained before start: {dropped} frame(s)")

        if not args.no_test:
            txrx_strict(
                bus,
                cro_id,
                dto_id,
                [0x05, ctr, station & 0xFF, (station >> 8) & 0xFF, 0, 0, 0, 0],
                args.timeout,
                "TEST",
                not args.skip_verbose,
            )
            ctr = (ctr + 1) & 0xFF

        dto = txrx_strict(
            bus,
            cro_id,
            dto_id,
            [0x01, ctr, station & 0xFF, (station >> 8) & 0xFF, 0, 0, 0, 0],
            args.timeout,
            "CONNECT",
            not args.skip_verbose,
        )
        ctr = (ctr + 1) & 0xFF
        if not ok(dto):
            print("CONNECT failed.")
            return 2

        dto = txrx_strict(
            bus,
            cro_id,
            dto_id,
            [0x1B, ctr, 0x02, 0x01, 0, 0, 0, 0],
            args.timeout,
            "GET_CCP_VERSION",
            not args.skip_verbose,
        )
        ctr = (ctr + 1) & 0xFF
        if ok(dto):
            print(f"CCP version: {dto[3]}.{dto[4]}")

        dto = txrx_strict(
            bus,
            cro_id,
            dto_id,
            [0x17, ctr, 0, 0, 0, 0, 0, 0],
            args.timeout,
            "EXCHANGE_ID",
            not args.skip_verbose,
        )
        ctr = (ctr + 1) & 0xFF
        if ok(dto):
            print(f"PROT_MASK: 0x{dto[6]:02X}")

        if not args.no_cal_page:
            dto = txrx_strict(
                bus,
                cro_id,
                dto_id,
                [0x09, ctr, 0, 0, 0, 0, 0, 0],
                args.timeout,
                "GET_ACTIVE_CAL_PAGE",
                not args.skip_verbose,
            )
            ctr = (ctr + 1) & 0xFF
            if ok(dto):
                ext = dto[3]
                addr = (dto[4] << 24) | (dto[5] << 16) | (dto[6] << 8) | dto[7]
                print(f"ACTIVE_CAL_PAGE: EXT=0x{ext:02X}, ADDR=0x{addr:08X}")

        if do_upload:
            ctr, data = upload_block(
                bus,
                cro_id,
                dto_id,
                args.timeout,
                not args.skip_verbose,
                ctr,
                upload_addr,
                upload_ext,
                upload_len,
            )
            if data is None:
                print("UPLOAD failed.")
                return 3
            print("\nUPLOAD RESULT HEX:")
            print(data.hex().upper())
            print(f"UPLOAD RESULT LEN: {len(data)}")

        txrx_strict(
            bus,
            cro_id,
            dto_id,
            [0x07, ctr, 0x00, 0x00, station & 0xFF, (station >> 8) & 0xFF, 0x00, 0x00],
            args.timeout,
            "DISCONNECT",
            not args.skip_verbose,
        )

        print("\nDONE: CCP PCAN basis sequence completed.")
        return 0
    finally:
        bus.close()


if __name__ == "__main__":
    raise SystemExit(main())


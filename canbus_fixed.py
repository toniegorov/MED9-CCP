from j2534_connection_fixed import J2534Connection
import can
import struct
import time
import sys
from collections import namedtuple


class CAN_MESSAGE():
  def __init__(self, id, data):
    self.id = id
    if isinstance(data, bytes):
      self.data = bytes(data)
    elif isinstance(data, bytearray):
      self.data = data
    elif isinstance(data, list):
      try:
        self.data = bytes(data)
      except Exception as e:
        raise TypeError(f"List elements must be integers between 0 and 255: {e}")
    else:
      raise TypeError(f"data must be bytes or list of integers, got {type(data).__name__}")

  def __str__(self):
    dlc = len(self.data)
    data_str = ' '.join(f'{b:02X}' for b in self.data)
    return f'{self.id:03X} [{dlc}] {data_str}'


class CANBUS:
  def __init__(self, dll_path: str = "", txid: int = 0x7C3, rxid: int = 0x7C4, verbose: bool = False):
    is_windows = sys.platform.startswith('win')
    
    if is_windows:
      if not dll_path:
        raise Exception("DLL path required!")
      
      if verbose:
        print(f"Using python-can with {dll_path}")
      try:
        self.bus = can.interface.Bus(bustype='j2534', channel=dll_path)
        if verbose:
          print("Connected via python-can j2534")
      except Exception as e:
        if verbose:
          print(f"python-can j2534 failed: {e}")
          print("Falling back to J2534Connection")
        self.bus = J2534Connection(dll_name=dll_path, txid=txid, rxid=rxid)
        self.bus.open()
    else:
      self.bus = can.interface.Bus(channel="can0", bustype="socketcan")

    self.debug = False

  def can_send(self, msg: CAN_MESSAGE):
    timeout = 1000
    can_msg = can.Message(
      arbitration_id=msg.id, data=msg.data, is_extended_id=False
    )
    self.bus.send(can_msg, timeout)
    pass

  def can_recv(self, timeout=1) -> CAN_MESSAGE:
    message = self.bus.recv(timeout)
    if message is not None:
      if self.debug:
        print(f"  BUS RECV: ID=0x{message.arbitration_id:03X} DLC={len(message.data)} DATA={message.data.hex()}")
      message = CAN_MESSAGE(message.arbitration_id, message.data)
    return message

  def print(self, *args):
    if self.debug:
      print(args)

  def disconnect(self):
    self.bus.close()
    pass

import queue
import threading
import logging

from j2534_fixed import J2534
from j2534_fixed import Protocol_ID
from j2534_fixed import Ioctl_ID
from j2534_fixed import Ioctl_Flags
from j2534_fixed import Ioctl_Parameters
from j2534_fixed import SCONFIG
from j2534_fixed import Error_ID
import can

import ctypes


class J2534Connection():
    """
    Sends and receives data through an ISO-TP socket. Makes cleaner code than SocketConnection but offers no additional functionality.
    The `can-isotp module <https://github.com/pylessard/python-can-isotp>`_ must be installed in order to use this src

    :param interface: The can interface to use (example: `can0`)
    :type interface: string
    :param rxid: The reception CAN id
    :type rxid: int
    :param txid: The transmission CAN id
    :type txid: int
    :param name: This name is included in the logger name so that its output can be redirected. The logger name will be ``Connection[<name>]``
    :type name: string
    :param tpsock: An optional ISO-TP socket to use instead of creating one.
    :type tpsock: isotp.socket
    :param args: Optional parameters list passed to ISO-TP socket binding method.
    :type args: list
    :param kwargs: Optional parameters dictionary passed to ISO-TP socket binding method.
    :type kwargs: dict

    """

    def __init__(
            self, dll_name: str = "", txid: int = 0x7C3, rxid: int = 0x7C4
    ):

        self.txid = txid
        self.rxid = rxid


        if dll_name == "":
            raise Exception('DLL not defined!')

        j2534DLL = (
            #"C:/Program Files (x86)/OpenECU/OpenPort 2.0/drivers/openport 2.0/op20pt32.dll"
            dll_name
        )

        debug = False
        self.logger = logging.getLogger()

        # Set up a J2534 interface using the DLL provided
        self.interface = J2534(windll=j2534DLL)

        # Set the protocol to ISO15765, Baud rate to 500000
        self.protocol = Protocol_ID.CAN
        self.baudrate = 500000

        # Open the interface (connect to the DLL)
        result, self.devID = self.interface.PassThruOpen()
        if result.name == 'ERR_DEVICE_NOT_CONNECTED':
            raise Exception("Device not connected!")

        if debug:
            result = self.interface.PassThruIoctl(
                Handle=0,
                IoctlID=Ioctl_Flags.TX_IOCTL_SET_DLL_DEBUG_FLAGS,
                ioctlInput=Ioctl_Flags.TX_IOCTL_DLL_DEBUG_FLAG_J2534_CALLS,
            )

        # Get the firmeware and DLL version etc, mainly for debugging output
        (
            self.result,
            self.firmwareVersion,
            self.dllVersion,
            self.apiVersion,
        ) = self.interface.PassThruReadVersion(self.devID)
        self.logger.info(
            "J2534 FirmwareVersion: "
            + str(self.firmwareVersion.value)
            + ", dllVersoin: "
            + str(self.dllVersion.value)
            + ", apiVersion"
            + str(self.apiVersion.value)
        )

        # get the channel ID of the interface (used for subsequent communication)
        self.result, self.channelID = self.interface.PassThruConnect(
            self.devID, self.protocol.value, self.baudrate
        )

        # Set the filters and clear the read buffer (filters will be set based on tx/rxids)
        self.result = self.interface.PassThruStartMsgFilter(
            self.channelID, self.protocol.value
        )
        self.result = self.interface.PassThruIoctl(
            self.channelID, Ioctl_ID.CLEAR_RX_BUFFER
        )

        # CCP over raw CAN: do not apply ISO15765 (ISO-TP) timing/ioctl settings here

        self.rxqueue = queue.Queue()
        self.exit_requested = False
        self.opened = False

    def resetCable(self):
        self.logger.info("Resetting cable/filter with Txid: " + str(hex(self.txid)))
        self.logger.info("Resetting cable/filter with rxid: " + str(hex(self.rxid)))

        self.result = self.interface.PassThruStartMsgFilter(
            self.channelID, self.protocol.value
        )
        self.result = self.interface.PassThruIoctl(
            self.channelID, Ioctl_ID.CLEAR_RX_BUFFER
        )

    def open(self):
        self.exit_requested = False
        self.rxthread = threading.Thread(target=self.rxthread_task)
        self.rxthread.daemon = True
        self.rxthread.start()
        self.opened = True
        self.logger.info("J2534 Connection opened")
        return self

    def __enter__(self):
        return self

    def __exit__(self, type, value, traceback):
        self.close()

    def is_open(self):
        return self.opened

    def rxthread_task(self):

        while not self.exit_requested:

            try:
                result, data, numMessages = self.interface.PassThruReadMsgs(
                    self.channelID, self.protocol.value, 1, 1
                )

                if data is not None:
                    self.rxqueue.put(data)
            except Exception:
                self.logger.critical("Exiting J2534 rx thread")
                self.exit_requested = True

    def close(self):
        self.exit_requested = True
        self.rxthread.join()
        result = self.interface.PassThruDisconnect(self.channelID)
        result = self.interface.PassThruClose(self.devID)
        self.opened = False
        self.logger.info("J2534 Connection closed")

    def specific_send(self, payload):
        result = self.interface.PassThruWriteMsgs(
            self.channelID, payload, self.protocol.value
        )

    def specific_wait_frame(self, timeout=4):
        if not self.opened:
            raise RuntimeError("J2534 Connection is not open")

        timedout = False
        frame = None
        try:
            frame = self.rxqueue.get(block=True, timeout=timeout)
            # frame = self.rxqueue.get(block=True, timeout=5)

        except queue.Empty:
            timedout = True

        if timedout:
            pass
            # raise Exception(
            #    "Did not received response from J2534 RxQueue (timeout=%s sec)"
            #    % timeout
            # )

        return frame

    def empty_rxqueue(self):
        while not self.rxqueue.empty():
            self.rxqueue.get()

    # Send and Receive Commands:
    def send(self, msg, timeout):
        """Send a CAN message"""
        Data = msg.arbitration_id.to_bytes(4, "big") + msg.data
        self.specific_send(Data)
        pass

    def recv(self, timeout):
        """Receive a CAN message"""
        frame = self.specific_wait_frame(timeout)
        if (frame is None):
            return frame
        # print(frame.hex())
        can_message_id = int.from_bytes(frame[0:4], "big")
        can_data = frame[4: len(frame)]

        msg = can.Message(
            arbitration_id=can_message_id, data=can_data, is_extended_id=False
        )
        return msg

"""Serial link to the CM7 firmware: splits the COM port byte stream into text log
lines, spectrum frames ("SF", Spectrum_Send in audio_record.c) and, in an
STFT_TEST_MODE build, test record blocks ("TV", Test_SendBlock).

    SF: A5 5A 'S' 'F' | u32 seq | u16 nbins | u8 format(1) | u8 flags | u8[nbins] | u16 checksum
    TV: A5 5A 'T' 'V' | u8 kind | u8 case | u32 info | u32 length | payload | u16 checksum
Checksums: sum of all bytes after the 4-byte sync up to the checksum, modulo 65536.
"""
import queue
import struct
import sys
import threading
import time

import numpy as np

SF_SYNC = b"\xA5\x5ASF"
TV_SYNC = b"\xA5\x5ATV"
SF_HDR = struct.Struct("<4sIHBB")
TV_HDR = struct.Struct("<4sBBII")
TV_KINDS = {1: "pcm", 2: "mag", 3: "power", 4: "cycles", 5: "send_cycles", 6: "meta"}
FULL_SCALE = 32768 * 511.5 / 2            # SPECTRUM_FULL_SCALE: 0 dBFS
DEFAULT_BAUD = 921600


def find_port():
    from serial.tools import list_ports
    for p in list_ports.comports():
        if "STLink" in (p.description or "") or "STMicroelectronics" in (p.manufacturer or ""):
            return p.device
    sys.exit("No ST-LINK virtual COM port found. Is the board connected? Or pass --port COMx.")


class StreamParser:
    def __init__(self):
        self.buf = bytearray()
        self.text = bytearray()
        self.bad_checksums = 0

    def feed(self, data):
        self.buf += data
        out = []
        while True:
            i = self.buf.find(b"\xA5\x5A")
            if i < 0:
                keep = 1 if self.buf.endswith(b"\xA5") else 0
                self._text(self.buf[:len(self.buf) - keep], out)
                del self.buf[:len(self.buf) - keep]
                return out
            self._text(self.buf[:i], out)
            del self.buf[:i]
            if len(self.buf) < 4:
                return out
            sync = bytes(self.buf[:4])
            if sync == SF_SYNC:
                if len(self.buf) < SF_HDR.size:
                    return out
                _, seq, nbins, fmt, _ = SF_HDR.unpack_from(self.buf)
                if nbins > 4096 or fmt != 1:
                    del self.buf[:1]
                    continue
                total = SF_HDR.size + nbins + 2
                if len(self.buf) < total:
                    return out
                body = bytes(self.buf[4:SF_HDR.size + nbins])
                (cks,) = struct.unpack_from("<H", self.buf, SF_HDR.size + nbins)
                if sum(body) & 0xFFFF != cks:
                    self.bad_checksums += 1
                    del self.buf[:1]
                    continue
                self.text.clear()
                out.append(("sf", seq, np.frombuffer(body[SF_HDR.size - 4:], dtype=np.uint8).copy()))
                del self.buf[:total]
            elif sync == TV_SYNC:
                if len(self.buf) < TV_HDR.size:
                    return out
                _, kind, case, info, length = TV_HDR.unpack_from(self.buf)
                if kind not in TV_KINDS or length > 1 << 20:
                    del self.buf[:1]
                    continue
                total = TV_HDR.size + length + 2
                if len(self.buf) < total:
                    return out
                body = bytes(self.buf[4:TV_HDR.size + length])
                (cks,) = struct.unpack_from("<H", self.buf, TV_HDR.size + length)
                if sum(body) & 0xFFFF != cks:
                    self.bad_checksums += 1
                    del self.buf[:1]
                    continue
                self.text.clear()
                out.append(("tv", TV_KINDS[kind], case, info, body[TV_HDR.size - 4:]))
                del self.buf[:total]
            else:
                self._text(self.buf[:1], out)
                del self.buf[:1]

    def _text(self, data, out):
        self.text += data
        while b"\n" in self.text:
            line, _, rest = self.text.partition(b"\n")
            self.text = bytearray(rest)
            line = bytes(line.rstrip(b"\r"))
            cut = max((i for i, c in enumerate(line) if not (32 <= c < 127 or c == 9)), default=-1)
            tail = line[cut + 1:]
            if cut >= 0:
                start = tail.find(b"[")
                tail = tail[start:] if start >= 0 else b""
            if tail:
                out.append(("text", tail.decode("ascii")))
        if len(self.text) > 4096:
            self.text.clear()


class Board:
    """Reader thread + helpers. Items arrive on .items: ("text", line), ("sf", seq, codes),
    ("tv", kind, case, info, payload)."""

    def __init__(self, port=None, baud=DEFAULT_BAUD, echo=True):
        import serial
        self.ser = serial.Serial(port or find_port(), baud, timeout=0.05)
        self.ser.reset_input_buffer()
        self.parser = StreamParser()
        self.items = queue.Queue()
        self.echo = echo
        self.stop = threading.Event()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        while not self.stop.is_set():
            data = self.ser.read(65536)
            if data:
                for item in self.parser.feed(data):
                    if item[0] == "text" and self.echo:
                        print("  board:", item[1], flush=True)
                    self.items.put(item)

    def send(self, data):
        self.ser.write(data)
        self.ser.flush()

    def get(self, timeout):
        try:
            return self.items.get(timeout=timeout)
        except queue.Empty:
            return None

    def drain(self):
        while self.get(0) is not None:
            pass

    def ensure_demo(self, timeout=15):
        """Make sure the STFT demo loop is running (it ignores 'S' twice: on, then already on)."""
        t_end = time.time() + timeout
        while time.time() < t_end:
            self.send(b"S")
            t1 = time.time() + 1.5
            while time.time() < t1:
                item = self.get(0.1)
                if item and (item[0] == "sf" or (item[0] == "text" and item[1].startswith(("[stft]", "[test]")))):
                    self.send(b"X")
                    time.sleep(0.3)
                    self.drain()
                    return True
        raise RuntimeError("the board did not start the STFT demo; is it flashed and connected?")

    def close(self):
        try:
            self.send(b"X")
        finally:
            self.stop.set()
            time.sleep(0.1)
            self.ser.close()


def quantize_db(mag):
    """Spectrum_Send's uint8 code for float magnitudes (float32 maths as on the board)."""
    m = np.asarray(mag, dtype=np.float32)
    with np.errstate(divide="ignore"):
        q = np.float32(2.0) * (np.float32(20.0) * np.log10(m / np.float32(FULL_SCALE)) + np.float32(127.5)) + np.float32(0.5)
    q = np.where(m > 0, q, np.float32(0.0))
    return np.clip(np.where(q <= 0, 0, np.where(q >= 255, 255, np.trunc(q))), 0, 255).astype(np.uint8)

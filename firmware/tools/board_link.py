"""Serial link to the CM7 firmware: splits the COM port byte stream into text log
lines, stream frames ("SF", Stream_Send in audio_record.c) and, in an
STFT_TEST_MODE build, test record blocks ("TV", Test_SendBlock).

    SF: A5 5A 'S' 'F' | u32 frame counter | u16 count | u8 format | u8 mode | payload | u16 checksum
        format 2 = int16, 3 = float32 (output modes 0..4, see MODES);
        format 1 = uint8 dB per bin, mode byte 0 (firmware before output modes)
    TV: A5 5A 'T' 'V' | u8 kind | u8 case | u32 info | u32 length | payload | u16 checksum
Checksums: sum of all bytes after the 4-byte sync up to the checksum, modulo 65536.

Items: ("text", line), ("pf", counter, mode, array) for formats 2/3, ("sf", seq, codes) for
format 1, ("tv", kind, case, info, payload).
"""
import queue
import struct
import sys
import threading
import time

import numpy as np

SF_SYNC = b"\xA5\x5ASF"
TV_SYNC = b"\xA5\x5ATV"
SF_HDR = struct.Struct("<4sIHBB")          # sync, counter, count, format, mode
SF_FORMATS = {1: np.dtype(np.uint8), 2: np.dtype("<i2"), 3: np.dtype("<f4")}
TV_HDR = struct.Struct("<4sBBII")
TV_KINDS = {1: "pcm", 2: "mag", 3: "power", 4: "cycles", 5: "send_cycles", 6: "meta",
            7: "mel", 8: "logmel", 9: "mel_cycles"}
# Output modes of the firmware (OutModeName / OutModeDesc in audio_record.c)
MODES = {
    0: {"name": "raw PCM", "format": 2, "count": 512, "units": "int16 samples (newest hop of each frame)"},
    1: {"name": "STFT magnitude", "format": 3, "count": 513, "units": "|X|, int16 scale, unnormalised FFT"},
    2: {"name": "STFT power", "format": 3, "count": 513, "units": "|X|^2, int16 scale, unnormalised FFT"},
    3: {"name": "Mel power", "format": 3, "count": 128, "units": "S = W |X|^2 / 32768^2 (PCM in [-1, 1))"},
    4: {"name": "log-Mel", "format": 3, "count": 128, "units": "ln(S + beta), beta = 1"},
}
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
        self.frames_by_format = {}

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
                _, seq, count, fmt, mode = SF_HDR.unpack_from(self.buf)
                if count > 4096 or fmt not in SF_FORMATS or (fmt != 1 and mode not in MODES):
                    del self.buf[:1]
                    continue
                nbytes = count * SF_FORMATS[fmt].itemsize
                total = SF_HDR.size + nbytes + 2
                if len(self.buf) < total:
                    return out
                body = bytes(self.buf[4:SF_HDR.size + nbytes])
                (cks,) = struct.unpack_from("<H", self.buf, SF_HDR.size + nbytes)
                if sum(body) & 0xFFFF != cks:
                    self.bad_checksums += 1
                    del self.buf[:1]
                    continue
                self.text.clear()
                data = np.frombuffer(body[SF_HDR.size - 4:], dtype=SF_FORMATS[fmt]).copy()
                if fmt == 1:
                    out.append(("sf", seq, data))
                else:
                    self.frames_by_format[fmt] = self.frames_by_format.get(fmt, 0) + 1
                    out.append(("pf", seq, mode, data))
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
                if item and (item[0] in ("sf", "pf") or
                             (item[0] == "text" and item[1].startswith(("[stft]", "[test]", "[mode]")))):
                    self.send(b"X")
                    time.sleep(0.3)
                    self.drain()
                    return True
        raise RuntimeError("the board did not start the STFT demo; is it flashed and connected?")

    def set_mode(self, mode, timeout=2.0):
        """Select output mode 0..4 ('M' + digit) and wait for the board's "[mode] N" reply.
        Other items received meanwhile are put back in order after the reply."""
        self.send(b"M" + str(int(mode)).encode())
        t_end = time.time() + timeout
        held = []
        try:
            while time.time() < t_end:
                item = self.get(0.1)
                if item is None:
                    continue
                if item[0] == "text" and item[1].startswith(f"[mode] {int(mode)} "):
                    return item[1]
                held.append(item)
            raise RuntimeError(f"no reply to M{mode}; is the firmware built from mel-log-features?")
        finally:
            for it in held:
                self.items.put(it)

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

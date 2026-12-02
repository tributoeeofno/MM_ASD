"""Live spectrogram of the STFT frames streamed by the CM7 firmware.

The board sends one binary frame per STFT hop (513 bins every 32 ms) over the
ST-LINK virtual COM port, mixed with its normal text log. This script finds the
frames, shows a scrolling spectrogram and the latest spectrum, and prints the
log lines to the console. Frame format: Spectrum_Send() in CM7/Src/audio_record.c.

Usage (from the repository root, with the project venv):
    .venv\\Scripts\\python firmware\\tools\\spectro_view.py
    .venv\\Scripts\\python firmware\\tools\\spectro_view.py --save run1.npz
    .venv\\Scripts\\python firmware\\tools\\spectro_view.py --headless 10

Needs pyserial, numpy and matplotlib (firmware/tools/requirements.txt).
The serial monitor must be closed: only one program can open the port.
"""
import argparse
import queue
import struct
import sys
import threading
import time

import numpy as np

SYNC = b"\xA5\x5ASF"
HDR = struct.Struct("<4sIHBB")          # sync, seq, nbins, format, flags
SAMPLE_RATE = 16000
HOP = 512
FRAME_RATE = SAMPLE_RATE / HOP           # 31.25 spectra per second
DEFAULT_BAUD = 921600


class FrameParser:
    """Splits the byte stream into text log lines and checked spectrum frames."""

    def __init__(self):
        self.buf = bytearray()
        self.text = bytearray()
        self.bad_checksums = 0

    def feed(self, data):
        self.buf += data
        out = []
        while True:
            i = self.buf.find(SYNC)
            if i < 0:
                # Hold back only a tail that could be the start of a split sync.
                keep = next((k for k in range(len(SYNC) - 1, 0, -1) if self.buf.endswith(SYNC[:k])), 0)
                self._text(self.buf[:len(self.buf) - keep], out)
                del self.buf[:len(self.buf) - keep]
                return out
            self._text(self.buf[:i], out)
            del self.buf[:i]
            if len(self.buf) < HDR.size:
                return out
            _, seq, nbins, fmt, _ = HDR.unpack_from(self.buf)
            total = HDR.size + nbins + 2
            if nbins > 4096 or fmt != 1:
                del self.buf[:1]              # not a real header; resync
                continue
            if len(self.buf) < total:
                return out
            body = bytes(self.buf[4:HDR.size + nbins])
            (checksum,) = struct.unpack_from("<H", self.buf, HDR.size + nbins)
            if sum(body) & 0xFFFF != checksum:
                self.bad_checksums += 1
                del self.buf[:1]
                continue
            # The board ends every log line before sending a frame, so unfinished
            # text here is left over from a rejected frame: discard it.
            self.text.clear()
            bins = np.frombuffer(body[HDR.size - 4:], dtype=np.uint8)
            out.append(("frame", seq, bins.astype(np.float32) / 2 - 127.5))
            del self.buf[:total]

    def _text(self, data, out):
        self.text += data
        while b"\n" in self.text:
            line, _, rest = self.text.partition(b"\n")
            self.text = bytearray(rest)
            line = bytes(line.rstrip(b"\r"))
            # Bytes of a rejected frame can precede a log line: keep only the
            # printable tail, and only if it is the whole line or a "[...]" log line.
            cut = max((i for i, c in enumerate(line) if not (32 <= c < 127 or c == 9)), default=-1)
            tail = line[cut + 1:]
            if cut >= 0:
                start = tail.find(b"[")
                tail = tail[start:] if start >= 0 else b""
            if tail:
                out.append(("text", tail.decode("ascii")))
        if len(self.text) > 4096:     # no newline in a long run: binary noise
            self.text.clear()


def find_port():
    from serial.tools import list_ports
    for p in list_ports.comports():
        if "STLink" in (p.description or "") or "STMicroelectronics" in (p.manufacturer or ""):
            return p.device
    sys.exit("No ST-LINK virtual COM port found. Is the board connected? Or pass --port COMx.")


class Link:
    """Reader thread plus the 'S'/'X' commands that switch streaming on and off."""

    def __init__(self, port, baud):
        import serial
        self.ser = serial.Serial(port, baud, timeout=0.1)
        self.ser.reset_input_buffer()   # drop log lines buffered while the port was closed
        self.items = queue.Queue()
        self.parser = FrameParser()
        self.got_frame = threading.Event()
        self.stop = threading.Event()
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._start_stream, daemon=True).start()

    def _read(self):
        while not self.stop.is_set():
            data = self.ser.read(4096)
            if data:
                for item in self.parser.feed(data):
                    if item[0] == "frame":
                        self.got_frame.set()
                    self.items.put(item)

    def _start_stream(self):
        # The first 'S' starts the demo if the board is still at its start screen;
        # the next one switches streaming on. Repeat until frames arrive.
        while not self.got_frame.is_set() and not self.stop.is_set():
            self.ser.write(b"S")
            self.got_frame.wait(1.5)

    def close(self):
        self.stop.set()
        try:
            self.ser.write(b"X")
            self.ser.flush()
        finally:
            self.ser.close()


class Recorder:
    """Collects frames, counts gaps in the sequence numbers, optionally saves them."""

    def __init__(self):
        self.seqs, self.frames = [], []
        self.last_seq = None
        self.missing = 0

    def add(self, seq, dbfs):
        if self.last_seq is not None and seq > self.last_seq + 1:
            self.missing += seq - self.last_seq - 1
        self.last_seq = seq
        self.seqs.append(seq)
        self.frames.append(dbfs)

    def save(self, path):
        np.savez_compressed(path, dbfs=np.array(self.frames, dtype=np.float32),
                            seq=np.array(self.seqs, dtype=np.uint32),
                            sample_rate=SAMPLE_RATE, hop=HOP, fft_size=1024)
        print(f"saved {len(self.frames)} frames to {path} (dbfs: frames x 513, dBFS)")


def drain(link, rec, on_frame=None):
    while True:
        try:
            item = link.items.get_nowait()
        except queue.Empty:
            return
        if item[0] == "text":
            print(item[1], flush=True)
        else:
            rec.add(item[1], item[2])
            if on_frame:
                on_frame(item[2])


def run_headless(link, rec, seconds):
    t_end = time.time() + seconds
    first = None
    while time.time() < t_end:
        drain(link, rec)
        if first is None and rec.frames:
            first = time.time()
        time.sleep(0.05)
    drain(link, rec)
    n = len(rec.frames)
    if n == 0:
        print("no frames received")
        return 1
    rate = (n - 1) / (time.time() - first) if n > 1 and first else 0.0
    last = rec.frames[-1]
    peak = int(np.argmax(last[1:])) + 1
    print(f"frames {n}, about {rate:.1f}/s (expected {FRAME_RATE}), missing {rec.missing}, "
          f"bad checksums {link.parser.bad_checksums}")
    print(f"last frame: median {np.median(last):.1f} dBFS, peak {last[peak]:.1f} dBFS "
          f"at {peak * SAMPLE_RATE / 1024:.0f} Hz")
    return 0


def run_gui(link, rec, seconds, floor, ceil):
    import matplotlib.pyplot as plt
    from matplotlib.animation import FuncAnimation

    ncols = int(seconds * FRAME_RATE)
    freqs = np.arange(513) * SAMPLE_RATE / 1024
    image = np.full((513, ncols), floor, dtype=np.float32)

    fig, (ax_s, ax_f) = plt.subplots(2, 1, figsize=(10, 7), height_ratios=[3, 1.3])
    im = ax_s.imshow(image, origin="lower", aspect="auto", cmap="magma", vmin=floor, vmax=ceil,
                     extent=[-seconds, 0, 0, SAMPLE_RATE / 2], interpolation="nearest")
    ax_s.set_ylabel("Frequency (Hz)")
    ax_s.set_xlabel("Time (s)")
    fig.colorbar(im, ax=ax_s, label="dBFS", pad=0.01)
    (line,) = ax_f.plot(freqs, np.full(513, floor))
    ax_f.set_xlim(0, SAMPLE_RATE / 2)
    ax_f.set_ylim(floor, ceil)
    ax_f.set_xlabel("Frequency (Hz)")
    ax_f.set_ylabel("dBFS")
    ax_f.grid(alpha=0.3)
    title = fig.suptitle("waiting for frames...")
    fig.tight_layout()

    def push(dbfs):
        image[:, :-1] = image[:, 1:]
        image[:, -1] = dbfs

    def update(_):
        drain(link, rec, push)
        im.set_data(image)
        if rec.frames:
            line.set_ydata(rec.frames[-1])
            title.set_text(f"frame {rec.last_seq}   received {len(rec.frames)}   "
                           f"missing {rec.missing}   bad checksums {link.parser.bad_checksums}")
        return im, line, title

    anim = FuncAnimation(fig, update, interval=60, cache_frame_data=False)  # noqa: F841 (keep a reference)
    plt.show()
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", help="COM port (default: find the ST-LINK virtual COM port)")
    ap.add_argument("--baud", type=int, default=DEFAULT_BAUD)
    ap.add_argument("--seconds", type=float, default=10, help="spectrogram width (default 10 s)")
    ap.add_argument("--floor", type=float, default=-120, help="colour scale minimum, dBFS")
    ap.add_argument("--ceil", type=float, default=-20, help="colour scale maximum, dBFS")
    ap.add_argument("--save", help="save every received frame to this .npz file on exit")
    ap.add_argument("--headless", type=float, metavar="SECONDS",
                    help="no window: receive for SECONDS, then print a summary")
    args = ap.parse_args()

    link = Link(args.port or find_port(), args.baud)
    print(f"connected to {link.ser.port} @ {args.baud}; starting stream (close the window to stop)")
    rec = Recorder()
    try:
        if args.headless:
            code = run_headless(link, rec, args.headless)
        else:
            code = run_gui(link, rec, args.seconds, args.floor, args.ceil)
    except KeyboardInterrupt:
        code = 0
    finally:
        link.close()
    if args.save and rec.frames:
        rec.save(args.save)
    return code


if __name__ == "__main__":
    sys.exit(main())

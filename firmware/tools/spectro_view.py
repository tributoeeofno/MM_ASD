"""Live viewer for every stage of the CM7 pipeline: PCM, STFT magnitude, STFT power, Mel power, log-Mel.

The board streams one stage at a time (its output mode). Pick the mode with the number keys 0-4 or
the buttons on the left: the viewer sends 'M' + digit to the board, and the display follows the mode
written in each received frame's header, so it always shows what is actually arriving. The board's
Wakeup button also changes the mode; the viewer follows that too.

    0  raw PCM          waveform, full scale = 1
    1  STFT magnitude   spectrogram, dBFS (0 dBFS = full-scale sine centred on a bin)
    2  STFT power       spectrogram, dB re the power of that sine (same scale as 1 by construction)
    3  Mel power        128-band image, 10 log10(S) dB, S from PCM scaled to [-1, 1)
    4  log-Mel          128-band image, ln(S + 1) (the features), colour range follows the data

Usage (from the repository root, with the project venv):
    .venv\\Scripts\\python firmware\\tools\\spectro_view.py                    # starts in mode 4 (log-Mel)
    .venv\\Scripts\\python firmware\\tools\\spectro_view.py --mode 1           # start in another mode
    .venv\\Scripts\\python firmware\\tools\\spectro_view.py --save run1.npz    # also save every frame on exit
    .venv\\Scripts\\python firmware\\tools\\spectro_view.py --headless 10 --mode 3

Needs pyserial, numpy and matplotlib (firmware/tools/requirements.txt). Only one program can open
the COM port: close the serial monitor first. Frame format: Stream_Send() in CM7/Src/audio_record.c.
"""
import argparse
import pathlib
import sys
import time

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import board_link as B  # noqa: E402

SAMPLE_RATE = 16000
HOP = 512
FRAME_RATE = SAMPLE_RATE / HOP           # 31.25 frames per second
FULL_SCALE = B.FULL_SCALE                # |X| of a full-scale sine centred on a bin
N_MELS = 128


def mel_band_hz(n_mels=N_MELS, fmin=0.0, fmax=8000.0):
    """Centre frequencies of the Slaney Mel bands (librosa.mel_frequencies, htk=False), no librosa needed."""
    f_sp, min_log_hz = 200.0 / 3, 1000.0
    min_log_mel = min_log_hz / f_sp
    logstep = np.log(6.4) / 27.0

    def hz_to_mel(f):
        return f / f_sp if f < min_log_hz else min_log_mel + np.log(f / min_log_hz) / logstep

    mels = np.linspace(hz_to_mel(fmin), hz_to_mel(fmax), n_mels + 2)
    hz = np.where(mels < min_log_mel, f_sp * mels, min_log_hz * np.exp(logstep * (mels - min_log_mel)))
    return hz[1:-1]


def to_display(mode, data):
    """Frame payload -> values plotted for that mode."""
    x = data.astype(np.float64)
    with np.errstate(divide="ignore"):
        if mode == 0:
            return x / 32768.0
        if mode == 1:
            return np.maximum(20 * np.log10(np.maximum(x, 1e-30) / FULL_SCALE), -140.0)
        if mode == 2:
            return np.maximum(10 * np.log10(np.maximum(x, 1e-30) / FULL_SCALE ** 2), -140.0)
        if mode == 3:
            return np.maximum(10 * np.log10(np.maximum(x, 1e-30)), -140.0)
    return x


UNITS = {0: "amplitude (full scale = 1)", 1: "dBFS", 2: "dB re full-scale sine power",
         3: "10 log10(S) dB", 4: "ln(S + 1)"}


class Recorder:
    """Counts received frames, gaps in the frame counter and mode changes; optionally keeps everything."""

    def __init__(self, keep):
        self.keep = keep
        self.frames = {m: [] for m in B.MODES}
        self.counters = {m: [] for m in B.MODES}
        self.last_seq = None
        self.missing = 0
        self.received = 0
        self.mode = None
        self.mode_changes = 0

    def add(self, seq, mode, data):
        if self.last_seq is not None and seq > self.last_seq + 1:
            self.missing += seq - self.last_seq - 1
        self.last_seq = seq
        self.received += 1
        if mode != self.mode:
            self.mode_changes += self.mode is not None
            self.mode = mode
        if self.keep:
            self.frames[mode].append(data)
            self.counters[mode].append(seq)

    def save(self, path):
        out = {"sample_rate": SAMPLE_RATE, "hop": HOP, "fft_size": 1024}
        for m, fr in self.frames.items():
            if fr:
                out[f"mode{m}"] = np.stack(fr)
                out[f"mode{m}_counter"] = np.array(self.counters[m], dtype=np.uint32)
        np.savez_compressed(path, **out)
        print(f"saved to {path}: " + ", ".join(f"mode{m} {len(f)} frames" for m, f in self.frames.items() if f))


def start(board, mode):
    board.ensure_demo()
    print(board.set_mode(mode))
    board.drain()
    board.send(b"S")


def drain(board, rec, on_frame=None):
    while True:
        item = board.get(0)
        if item is None:
            return
        if item[0] == "text":
            print(item[1], flush=True)
        elif item[0] == "pf":
            rec.add(item[1], item[2], item[3])
            if on_frame:
                on_frame(item[2], item[3])


def run_headless(board, rec, seconds):
    t_end = time.time() + seconds
    first = None
    last_frame = {}
    while time.time() < t_end:
        drain(board, rec, lambda m, d: last_frame.__setitem__(m, d))
        if first is None and rec.received:
            first = time.time()
        time.sleep(0.05)
    drain(board, rec, lambda m, d: last_frame.__setitem__(m, d))
    if rec.received == 0:
        print("no frames received")
        return 1
    rate = (rec.received - 1) / (time.time() - first) if rec.received > 1 and first else 0.0
    print(f"frames {rec.received}, about {rate:.1f}/s (expected {FRAME_RATE}), missing {rec.missing}, "
          f"bad checksums {board.parser.bad_checksums}, mode changes {rec.mode_changes}")
    for m, d in last_frame.items():
        v = to_display(m, d)
        print(f"last mode-{m} frame ({B.MODES[m]['name']}, {len(d)} values): min {v.min():.4g}, "
              f"median {np.median(v):.4g}, max {v.max():.4g} {UNITS[m]}")
    return 0


def run_gui(board, rec, seconds, snapshot=None, snapshot_seconds=4.0):
    import matplotlib
    if snapshot:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.animation import FuncAnimation
    from matplotlib.widgets import RadioButtons

    ncols = int(seconds * FRAME_RATE)
    freqs = np.arange(513) * SAMPLE_RATE / 1024
    mel_hz = mel_band_hz()
    state = {"mode": None, "image": None, "wave": np.zeros(ncols * HOP), "requested": None}

    fig = plt.figure(figsize=(11, 7.5))
    ax_img = fig.add_axes([0.29, 0.42, 0.61, 0.48])
    ax_cbar = fig.add_axes([0.915, 0.42, 0.015, 0.48])
    ax_line = fig.add_axes([0.29, 0.13, 0.61, 0.19])
    ax_radio = fig.add_axes([0.01, 0.55, 0.19, 0.30])
    ax_radio.set_title("output mode\n(keys 0-4)", fontsize=9)
    radio = RadioButtons(ax_radio, [f"{m}  {B.MODES[m]['name']}" for m in B.MODES], active=4)
    title = fig.suptitle("waiting for frames...", fontsize=11)
    status = fig.text(0.29, 0.015, "", fontsize=8, color="#555555")
    artists = {}

    def request(mode):
        state["requested"] = mode
        board.send(b"M" + str(mode).encode())

    def on_radio(label):
        request(int(label.split()[0]))

    def on_key(event):
        if event.key in tuple("01234"):
            request(int(event.key))

    radio.on_clicked(on_radio)
    fig.canvas.mpl_connect("key_press_event", on_key)

    def setup(mode):
        """Rebuild both axes for a new mode."""
        state["mode"] = mode
        ax_img.clear()
        ax_line.clear()
        ax_cbar.clear()
        ax_cbar.set_visible(mode != 0)
        artists.clear()
        info = B.MODES[mode]
        if mode == 0:
            state["wave"][:] = 0
            t = np.arange(ncols * HOP) / SAMPLE_RATE - seconds
            (artists["wave"],) = ax_img.plot(t, state["wave"], lw=0.5)
            ax_img.set_xlim(-seconds, 0)
            ax_img.set_ylim(-1, 1)
            ax_img.set_ylabel(UNITS[0])
            ax_img.set_xlabel("time (s)")
            (artists["line"],) = ax_line.plot(np.arange(HOP) / SAMPLE_RATE * 1000, np.zeros(HOP), lw=0.8)
            ax_line.set_xlim(0, HOP / SAMPLE_RATE * 1000)
            ax_line.set_ylim(-1, 1)
            ax_line.set_xlabel("time within the latest hop (ms)")
            ax_line.set_ylabel(UNITS[0])
        else:
            nb = info["count"]
            lo, hi = {1: (-120, -20), 2: (-120, -20), 3: (-90, 40), 4: (0, 1)}[mode]
            state["image"] = np.full((nb, ncols), lo, dtype=np.float32)
            if mode in (1, 2):
                extent, ylab, x = [-seconds, 0, 0, SAMPLE_RATE / 2], "frequency (Hz)", freqs
                ax_line.set_xlabel("frequency (Hz)")
            else:
                extent, ylab, x = [-seconds, 0, -0.5, nb - 0.5], "Mel band", np.arange(nb)
                ax_line.set_xlabel("Mel band (tick labels: centre frequency, Hz)")
                ticks = [0, 16, 32, 48, 64, 80, 96, 112, 127]
                ax_line.set_xticks(ticks, [f"{i}\n{mel_hz[i]:.0f}" for i in ticks])
            artists["im"] = ax_img.imshow(state["image"], origin="lower", aspect="auto", cmap="magma",
                                          vmin=lo, vmax=hi, extent=extent, interpolation="nearest")
            fig.colorbar(artists["im"], cax=ax_cbar, label=UNITS[mode])
            ax_img.set_ylabel(ylab)
            ax_img.set_xlabel("time (s)")
            (artists["line"],) = ax_line.plot(x, np.full(nb, lo), lw=0.9)
            ax_line.set_xlim(x[0], x[-1])
            ax_line.set_ylim(lo, hi)
            ax_line.set_ylabel(UNITS[mode])
        ax_line.grid(alpha=0.3)
        radio.eventson = False
        radio.set_active(mode)
        radio.eventson = True

    def push(mode, data):
        if mode != state["mode"]:
            setup(mode)
        v = to_display(mode, data)
        if mode == 0:
            w = state["wave"]
            w[:-HOP] = w[HOP:]
            w[-HOP:] = v
            state["last"] = v
        else:
            img = state["image"]
            img[:, :-1] = img[:, 1:]
            img[:, -1] = v
            state["last"] = v

    def update(_):
        drain(board, rec, push)
        mode = state["mode"]
        if mode is None:
            return []
        if mode == 0:
            artists["wave"].set_ydata(state["wave"])
            artists["line"].set_ydata(state.get("last", np.zeros(HOP)))
        else:
            artists["im"].set_data(state["image"])
            artists["line"].set_ydata(state.get("last"))
            if mode == 4:   # features: colour range follows the data
                top = float(max(0.05, np.percentile(state["image"], 99.5)))
                artists["im"].set_clim(0, top)
                ax_line.set_ylim(0, top * 1.05)
        info = B.MODES[mode]
        pending = "" if state["requested"] in (None, mode) else f"   (switching to mode {state['requested']}...)"
        title.set_text(f"Mode {mode}: {info['name']}  [{UNITS[mode]}]{pending}")
        status.set_text(f"{info['count']} values per frame: {info['units']}   |   frame {rec.last_seq}   "
                        f"received {rec.received}   missing {rec.missing}   bad checksums {board.parser.bad_checksums}")
        return []

    if snapshot:                      # no window: run the same updates, then save the figure
        t_end = time.time() + snapshot_seconds
        while time.time() < t_end:
            update(0)
            time.sleep(0.06)
        update(0)
        fig.savefig(snapshot, dpi=90)
        print(f"saved {snapshot}")
        return 0
    anim = FuncAnimation(fig, update, interval=60, cache_frame_data=False)  # noqa: F841 (keep a reference)
    plt.show()
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", help="COM port (default: find the ST-LINK virtual COM port)")
    ap.add_argument("--baud", type=int, default=B.DEFAULT_BAUD)
    ap.add_argument("--mode", type=int, default=4, choices=range(5), help="output mode to start in (default 4, log-Mel)")
    ap.add_argument("--seconds", type=float, default=10, help="width of the scrolling display (default 10 s)")
    ap.add_argument("--save", help="save every received frame to this .npz file on exit")
    ap.add_argument("--headless", type=float, metavar="SECONDS", help="no window: receive for SECONDS, then print a summary")
    ap.add_argument("--snapshot", metavar="PNG", help="no window: draw for 4 s, save the figure to PNG and exit")
    args = ap.parse_args()

    board = B.Board(args.port, args.baud, echo=False)
    print(f"connected to {board.ser.port} @ {args.baud}; close the window to stop")
    rec = Recorder(keep=bool(args.save))
    try:
        start(board, args.mode)
        if args.headless:
            code = run_headless(board, rec, args.headless)
        else:
            code = run_gui(board, rec, args.seconds, snapshot=args.snapshot)
    except KeyboardInterrupt:
        code = 0
    finally:
        board.close()
    if args.save and rec.received:
        rec.save(args.save)
    return code


if __name__ == "__main__":
    sys.exit(main())

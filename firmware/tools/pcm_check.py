"""Analyse a PCM capture dumped by the CM7 firmware (PcmCapture_Run in audio_record.c).

Reads the text between PCM_BEGIN and PCM_END, decides whether the 16-bit words are
signed (two's complement) or offset-binary, compares the two channels, and writes a
WAV file next to the capture so you can listen to it.

Usage:
    python firmware/tools/pcm_check.py <capture.txt> [--wav out.wav]

Standard library only. fw.ps1 capture saves the capture file and runs this script.
"""
import argparse
import math
import sys
import wave
from pathlib import Path

MAX_LAG = 8  # samples; the two on-board microphones are close together


def read_capture(path):
    header, words, inside = None, [], False
    for raw in Path(path).read_text(errors="replace").splitlines():
        line = raw.strip()
        if line.startswith("PCM_BEGIN"):
            header = dict(kv.split("=", 1) for kv in line.split()[1:])
            words, inside = [], True
        elif line == "PCM_END" and inside:
            inside = False
        elif inside and line:
            if len(line) % 4:
                raise ValueError(f"malformed dump line ({len(line)} chars): {line[:40]}...")
            words.extend(int(line[i:i + 4], 16) for i in range(0, len(line), 4))
    if header is None:
        raise ValueError("no PCM_BEGIN found")
    if inside:
        raise ValueError("PCM_END missing: the dump was cut off")
    channels, frames = int(header["channels"]), int(header["frames"])
    if len(words) != channels * frames:
        raise ValueError(f"expected {channels * frames} words, got {len(words)}")
    return header, words


def as_signed(w):
    return w - 0x10000 if w & 0x8000 else w


def mean(xs):
    return sum(xs) / len(xs)


def rms(xs):
    return math.sqrt(sum(x * x for x in xs) / len(xs))


def roughness(xs):
    """Mean absolute step between neighbouring samples. A wrong interpretation
    wraps around +/-32768 at every zero crossing, which makes this huge."""
    return mean([abs(b - a) for a, b in zip(xs, xs[1:])])


def dbfs(x):
    return 20 * math.log10(x / 32768) if x > 0 else float("-inf")


def correlation(a, b, lag):
    if lag >= 0:
        a, b = a[lag:], b[:len(b) - lag]
    else:
        a, b = a[:lag], b[-lag:]
    ma, mb = mean(a), mean(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return num / den if den else 0.0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("capture")
    ap.add_argument("--wav", help="output WAV path (default: capture path with .wav)")
    args = ap.parse_args()

    header, words = read_capture(args.capture)
    rate, channels = int(header["rate"]), int(header["channels"])
    raw = [words[c::channels] for c in range(channels)]
    print(f"capture: {len(raw[0])} frames x {channels} channels at {rate} Hz")

    # 1. Signedness: whichever interpretation gives the smoother waveform is right.
    signed = [[as_signed(w) for w in ch] for ch in raw]
    offset = [[w - 0x8000 for w in ch] for ch in raw]
    r_signed = sum(roughness(ch) for ch in signed)
    r_offset = sum(roughness(ch) for ch in offset)
    is_signed = r_signed <= r_offset
    print("\nSignedness")
    for c in range(channels):
        print(f"  ch{c}: mean as int16 {mean(signed[c]):9.1f} | mean as uint16 {mean(raw[c]):9.1f}"
              f" | roughness int16 {roughness(signed[c]):8.1f}, offset-binary {roughness(offset[c]):8.1f}")
    ratio = max(r_signed, r_offset) / max(min(r_signed, r_offset), 1e-9)
    verdict = "SIGNED int16 (two's complement)" if is_signed else "OFFSET-BINARY (subtract 0x8000)"
    print(f"  -> {verdict}; the other reading is {ratio:.1f}x rougher"
          + ("" if ratio > 3 else "  [weak evidence: capture again with a louder sound]"))

    pcm = signed if is_signed else offset

    # 2. Channels: level, similarity, relative delay.
    print("\nChannels")
    levels = []
    for c in range(channels):
        level = rms([x - mean(pcm[c]) for x in pcm[c]])
        levels.append(level)
        print(f"  ch{c}: rms {level:8.1f} ({dbfs(level):6.1f} dBFS), "
              f"peak {max(abs(x) for x in pcm[c])}")
    if channels == 2:
        same = sum(1 for a, b in zip(raw[0], raw[1]) if a == b)
        best = max(range(-MAX_LAG, MAX_LAG + 1), key=lambda k: correlation(pcm[0], pcm[1], k))
        print(f"  identical frames: {same} of {len(raw[0])}")
        print(f"  correlation at lag 0: {correlation(pcm[0], pcm[1], 0):.3f}; "
              f"best lag {best:+d} samples ({correlation(pcm[0], pcm[1], best):.3f})")
        if same > 0.9 * len(raw[0]):
            print("  -> the channels are copies: both PDM filters read the same microphone")
        else:
            louder = 0 if levels[0] >= levels[1] else 1
            diff = abs(dbfs(levels[0]) - dbfs(levels[1]))
            print(f"  -> two different microphones. ch{louder} is louder by {diff:.1f} dB, so the sound "
                  f"you made was nearer the microphone on ch{louder}")
            print("     (ch0 = PDM byte lane 0, ch1 = byte lane 1; see BSP_AUDIO_IN_PDMToPCM)")

    # 3. WAV for listening (always written as signed 16-bit).
    out = Path(args.wav) if args.wav else Path(args.capture).with_suffix(".wav")
    with wave.open(str(out), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(len(pcm[0])):
            for c in range(channels):
                frames += int(pcm[c][i]).to_bytes(2, "little", signed=True)
        w.writeframes(bytes(frames))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as e:
        sys.exit(f"pcm_check: {e}")

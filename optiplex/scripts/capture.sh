#!/usr/bin/env bash
# ============================================================
# capture.sh — RF capture pipeline
# Runs on capture node (OptiPlex 5060 / Ubuntu).
# Feeds rtl_fm → sox → timestamped WAV files in SPOOL_DIR.
# dispatch_agent.py handles archiving + DB insert after each close.
#
# 2026-12-07 (Aria): tuned for WQCF320 Harrison Fire Dispatch.
# Live tuning session: notch 1687 Hz / 60 Hz wide (persistent
# tone), gain 3.0 dB, PPM 0.
#
# 2026-12-07 later (Aria): squelch gate retuned after the gate
# produced a single 700-second "So So So" file instead of
# catching real dispatches.
#
# 2026-12-08 (Aria): CRITICAL FIX — the ffmpeg `volume=40`
# filter (inherited from the tuner tool, where 40 is a
# multiplicative factor near unity) was multiplying audio by 40x,
# hard-clipping every recording (Peak 0 dB, RMS -3.5 dB, flat
# factor 28.8). That clipping is why transcripts came out as
# "So So So..." — Whisper was hearing distorted garbage. The
# tuner's volume semantics differ from capture's; removed the
# stage here entirely. Also lowered rtl_fm gain 3.0 → 0.0 so the
# signal lands with headroom, and tightened the gate: 70% open /
# 20% close to reject the noise bursts that were producing
# 1-6 hour stuck-open segments.
# All tuning values set via environment variables (see unit file).
# ============================================================

FREQ="${RTL_FREQ:-460.6375M}"
SAMPLE_RATE="${RTL_SAMPLE_RATE:-170k}"
GAIN="${RTL_GAIN:-0.0}"
PPM="${RTL_PPM:-0}"

# Notch the persistent 1687 Hz tone (Aria tuning session 2026-12-07)
NOTCH_F="${RTL_NOTCH_F:-1687}"
NOTCH_W="${RTL_NOTCH_W:-60}"

# Silence gate — tightened to reject noise (Aria 2026-12-08)
SOX_SILENCE_ABOVE_DUR="${SOX_SILENCE_ABOVE_DUR:-0.3}"
SOX_SILENCE_ABOVE_THR="${SOX_SILENCE_ABOVE_THR:-70%}"
SOX_SILENCE_BELOW_DUR="${SOX_SILENCE_BELOW_DUR:-2.0}"
SOX_SILENCE_BELOW_THR="${SOX_SILENCE_BELOW_THR:-20%}"

SPOOL_DIR="${SPOOL_DIR:-/var/spool/dispatch}"

mkdir -p "$SPOOL_DIR"

cleanup() {
    echo "[capture] Signal received, stopping."
    kill "$FF_PID" 2>/dev/null
    wait "$FF_PID" 2>/dev/null
    exit 0
}
trap cleanup SIGTERM SIGINT

echo "[capture] Starting capture on $FREQ (gain=$GAIN, ppm=$PPM, notch=${NOTCH_F}Hz w=${NOTCH_W}Hz)"

rtl_fm \
    -f "$FREQ" \
    -M fm \
    -s "$SAMPLE_RATE" \
    -g "$GAIN" \
    -E dc \
    -E deemp \
    -p "$PPM" \
    2>/dev/null | \
ffmpeg -hide_banner -loglevel error \
    -f s16le -ar "$SAMPLE_RATE" -ac 1 -i pipe:0 \
    -af "highpass=f=400,lowpass=f=3500,equalizer=f=${NOTCH_F}:width_type=h:width=${NOTCH_W}:g=-30" \
    -f s16le pipe:1 2>/dev/null | \
sox -t raw -r "$SAMPLE_RATE" -e signed -b 16 -c 1 - \
    --no-show-progress \
    "$SPOOL_DIR/harrisonfr_$(date +%Y%m%d_%H%M%S).wav" \
    silence 1 "$SOX_SILENCE_ABOVE_DUR" "$SOX_SILENCE_ABOVE_THR" \
             1 "$SOX_SILENCE_BELOW_DUR" "$SOX_SILENCE_BELOW_THR" \
    : newfile : restart &

FF_PID=$!
echo "[capture] pipeline PID: $FF_PID"
wait "$FF_PID"
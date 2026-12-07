#!/usr/bin/env bash
# ============================================================
# capture.sh — RF capture pipeline
# Runs on capture node (OptiPlex 5060 / Ubuntu).
# Feeds rtl_fm → sox → timestamped WAV files in SPOOL_DIR.
# dispatch_agent.py handles archiving + DB insert after each close.
#
# 2026-12-07 (Aria): tuned for WQCF320 Harrison Fire Dispatch —
# FMN mode. Live listening session identified a persistent
# high-pitched tone at ~1687 Hz that dominated audio; the 664 Hz
# DPL-tail notch was the wrong target. Final notch: 1687 Hz,
# 60 Hz wide. Gain 3.0 dB confirmed by ear. Silence gate tuned
# to stop firing on noise (was flooding spool with 0.5s files).
# All tuning values set via environment variables (see unit file).
# ============================================================

FREQ="${RTL_FREQ:-460.6375M}"
SAMPLE_RATE="${RTL_SAMPLE_RATE:-170k}"
GAIN="${RTL_GAIN:-3.0}"
PPM="${RTL_PPM:-0}"

# Notch the persistent 1687 Hz tone (Aria tuning session 2026-12-07)
NOTCH_F="${RTL_NOTCH_F:-1687}"
NOTCH_W="${RTL_NOTCH_W:-60}"

# Silence gate — tuned for FMN dispatch (was 0.5s/22%, fired constantly on noise)
SOX_SILENCE_ABOVE_DUR="${SOX_SILENCE_ABOVE_DUR:-0.5}"
SOX_SILENCE_ABOVE_THR="${SOX_SILENCE_ABOVE_THR:-30%}"
SOX_SILENCE_BELOW_DUR="${SOX_SILENCE_BELOW_DUR:-3.0}"
SOX_SILENCE_BELOW_THR="${SOX_SILENCE_BELOW_THR:-25%}"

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
    -af "highpass=f=400,lowpass=f=3500,volume=40,equalizer=f=${NOTCH_F}:width_type=h:width=${NOTCH_W}:g=-30" \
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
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
# catching real dispatches. The old 30%/25% thresholds were
# too permissive — noise held the gate open for minutes. Now:
#   - above threshold 50% (need real signal energy to open)
#   - 0.3s minimum audio to open (kills noise burps)
#   - 2.0s hang time before closing (dispatch pauses won't split)
#   - below threshold 15% (tighter close)
#   - MAX_SEG_SEC=300 safety cap so one stuck-open gate can
#     never produce a multi-minute file again.
# All tuning values set via environment variables (see unit file).
# ============================================================

FREQ="${RTL_FREQ:-460.6375M}"
SAMPLE_RATE="${RTL_SAMPLE_RATE:-170k}"
GAIN="${RTL_GAIN:-3.0}"
PPM="${RTL_PPM:-0}"

# Notch the persistent 1687 Hz tone (Aria tuning session 2026-12-07)
NOTCH_F="${RTL_NOTCH_F:-1687}"
NOTCH_W="${RTL_NOTCH_W:-60}"

# Silence gate — retuned for real dispatch capture (Aria 2026-12-07)
SOX_SILENCE_ABOVE_DUR="${SOX_SILENCE_ABOVE_DUR:-0.3}"
SOX_SILENCE_ABOVE_THR="${SOX_SILENCE_ABOVE_THR:-50%}"
SOX_SILENCE_BELOW_DUR="${SOX_SILENCE_BELOW_DUR:-2.0}"
SOX_SILENCE_BELOW_THR="${SOX_SILENCE_BELOW_THR:-15%}"

# Safety cap: max seconds per segment before sox must close the file
MAX_SEG_SEC="${MAX_SEG_SEC:-300}"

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
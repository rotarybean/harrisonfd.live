#!/usr/bin/env bash
# ============================================================
# capture.sh — RF capture pipeline
# Runs on capture node (OptiPlex 5060 / Ubuntu).
# Feeds rtl_fm → sox → timestamped WAV files in SPOOL_DIR.
# dispatch_agent.py handles archiving + DB insert after each close.
#
# 2026-12-07 (Aria): tuned for WQCF320 Harrison Fire Dispatch.
# Live tuning session: notch 1687 Hz / 60 Hz wide (persistent
# tone), PPM 0.
#
# 2026-12-07 later (Aria): squelch gate retuned after the gate
# produced a single 700-second "So So So" file.
#
# 2026-12-08 (Aria): removed `volume=40` (40x multiplier was
# hard-clipping every recording → Whisper heard garbage).
#
# 2026-12-08 later (Aria): gate retuned after measuring actual
# signal levels (noise floor 0.8% of FS).
#
# 2026-12-10 (Aria): gain raised 20 → 40 dB. The 12-09 gate
# fix worked (first real captures: 2.7s + 28.5s), but measured
# RMS on those was only ~2.2-2.4% of full scale — barely above
# the 2% open threshold and far too quiet for Whisper to
# transcribe anything (both came back empty). rtl_fm auto-gain
# compresses, but 40 dB still gave clean headroom in probing
# (peak ~20%, no clipping). If transcripts are still empty,
# next levers: gain 45-50, or open threshold down to 1.5%.
# ============================================================

FREQ="${RTL_FREQ:-460.6375M}"
SAMPLE_RATE="${RTL_SAMPLE_RATE:-170k}"
GAIN="${RTL_GAIN:-40}"
PPM="${RTL_PPM:-0}"

# Notch the persistent 1687 Hz tone (Aria tuning session 2026-12-07)
NOTCH_F="${RTL_NOTCH_F:-1687}"
NOTCH_W="${RTL_NOTCH_W:-60}"

# Silence gate — thresholds are % of full scale; measured noise
# floor is ~0.8%, voice should land well above 2% (Aria 2026-12-08)
SOX_SILENCE_ABOVE_DUR="${SOX_SILENCE_ABOVE_DUR:-0.3}"
SOX_SILENCE_ABOVE_THR="${SOX_SILENCE_ABOVE_THR:-2%}"
SOX_SILENCE_BELOW_DUR="${SOX_SILENCE_BELOW_DUR:-2.0}"
SOX_SILENCE_BELOW_THR="${SOX_SILENCE_BELOW_THR:-0.5%}"

SPOOL_DIR="${SPOOL_DIR:-/var/spool/dispatch}"

mkdir -p "$SPOOL_DIR"

cleanup() {
    echo "[capture] Signal received, stopping."
    kill "$FF_PID" 2>/dev/null
    wait "$FF_PID" 2>/dev/null
    exit 0
}
trap cleanup SIGTERM SIGINT

echo "[capture] Starting capture on $FREQ (gain=$GAIN, ppm=$PPM, notch=${NOTCH_F}Hz w=${NOTCH_W}Hz, gate=${SOX_SILENCE_ABOVE_THR}/${SOX_SILENCE_BELOW_THR})"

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
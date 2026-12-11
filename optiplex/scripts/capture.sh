#!/usr/bin/env bash
# ============================================================
# capture.sh — Audio line-in capture pipeline
# Runs on capture node (OptiPlex 5060 / Ubuntu).
# Captures from the onboard audio line/mic input (ALSA) via
# sox → timestamped WAV files in SPOOL_DIR.
# dispatch_agent.py handles archiving + DB insert after each close.
#
# HISTORY: This script previously captured via RTL-SDR
# (rtl_fm → ffmpeg → sox). That path was abandoned 2026-12-11
# after weeks of tuning: persistent 1687 Hz tone, DPL leakage,
# 40x clipping bug, unreachable gate thresholds, and finally
# signal levels too quiet for Whisper even at max usable gain.
# The RTL-SDR version is preserved in git history (commit
# 9f991a01cd and earlier) if it's ever revisited.
#
# NEW PIPELINE (2026-12-11, Aria):
# Spare handheld radio (Spenser's) sits on the power dock,
# tuned to WQCF320 Harrison Fire Dispatch (460.6375, FMN,
# 664 DPL). Its speaker output feeds the OptiPlex line/mic
# input via a 3.5mm cable. The radio's own squelch and volume
# control handle RF-side gating and level — this script only
# needs to digitize and segment on voice.
#
# Hardware: HDA Intel PCH (ALC3234), device hw:0,0.
# ALSA config applied at boot by dispatch-linein.service:
#   Input Source = Headphone Mic, Capture Volume 40/63, on.
#
# Silence gate: thresholds are % of full scale. A handheld
# speaker into mic-in should produce strong levels (unlike the
# SDR path); 5% open / 1% close is a reasonable start, tune
# from measured RMS of real recordings if needed.
# ============================================================

SAMPLERATE="${LINEIN_SAMPLERATE:-48000}"
CAPTURE_DEV="${LINEIN_DEVICE:-hw:0,0}"
LINEIN_GAIN="${LINEIN_GAIN:-40}"

# Silence gate — voice-activity segmentation
SOX_SILENCE_ABOVE_DUR="${SOX_SILENCE_ABOVE_DUR:-0.3}"
SOX_SILENCE_ABOVE_THR="${SOX_SILENCE_ABOVE_THR:-5%}"
SOX_SILENCE_BELOW_DUR="${SOX_SILENCE_BELOW_DUR:-2.0}"
SOX_SILENCE_BELOW_THR="${SOX_SILENCE_BELOW_THR:-1%}"

SPOOL_DIR="${SPOOL_DIR:-/var/spool/dispatch}"

mkdir -p "$SPOOL_DIR"

# Apply ALSA capture config (idempotent; also done by unit file)
amixer -c 0 cset numid=12 1        >/dev/null 2>&1 || true   # Input Source: Headphone Mic
amixer -c 0 cset numid=14 "$LINEIN_GAIN" >/dev/null 2>&1 || true  # Capture Volume
amixer -c 0 cset numid=15 on       >/dev/null 2>&1 || true   # Capture Switch

cleanup() {
    echo "[capture] Signal received, stopping."
    kill "$SOX_PID" 2>/dev/null
    wait "$SOX_PID" 2>/dev/null
    exit 0
}
trap cleanup SIGTERM SIGINT

echo "[capture] Starting line-in capture from $CAPTURE_DEV @ ${SAMPLERATE}Hz (gain=$LINEIN_GAIN, gate=${SOX_SILENCE_ABOVE_THR}/${SOX_SILENCE_BELOW_THR})"

sox -t alsa "$CAPTURE_DEV" \
    -r "$SAMPLERATE" -c 2 -e signed -b 16 \
    --no-show-progress \
    "$SPOOL_DIR/harrisonfr_$(date +%Y%m%d_%H%M%S).wav" \
    silence 1 "$SOX_SILENCE_ABOVE_DUR" "$SOX_SILENCE_ABOVE_THR" \
             1 "$SOX_SILENCE_BELOW_DUR" "$SOX_SILENCE_BELOW_THR" \
    : newfile : restart &

SOX_PID=$!
echo "[capture] pipeline PID: $SOX_PID"
wait "$SOX_PID"
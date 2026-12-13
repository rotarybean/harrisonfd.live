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
# 664 DPL). Its speaker output feeds the OptiPlex front
# combo jack (mic path) via a 3.5mm mono cable. The radio's
# own squelch and volume control handle RF-side gating and
# level — this script only needs to digitize and segment.
#
# GATE PHILOSOPHY (2026-12-13, Spenser): the handheld handles
# squelch. Once the gate opens on ANY audio, low-level static
# (pauses in speech, tail of transmission) must keep it OPEN;
# only pure silence closes it. Previous gate (5% open / 1%
# close, 2s hang) was cutting off transmission starts and
# fragmenting mid-speech. Now:
#   - open  at 0.5% (any audible audio opens the gate)
#   - close at 0.1% (only near-silence closes it)
#   - hang 6.0s (generous pause tolerance)
# If the band never goes fully silent, raise the close
# threshold or shorten the hang — but start permissive.
#
# Hardware: HDA Intel PCH (ALC3234), device hw:0,0.
# ALSA config applied at boot by dispatch-linein.service:
#   Input Source = Headphone Mic, Capture Volume, on.
# ============================================================

SAMPLERATE="${LINEIN_SAMPLERATE:-48000}"
CAPTURE_DEV="${LINEIN_DEVICE:-hw:0,0}"
LINEIN_GAIN="${LINEIN_GAIN:-40}"

# Silence gate — permissive open, silence-only close (Aria 2026-12-13)
SOX_SILENCE_ABOVE_DUR="${SOX_SILENCE_ABOVE_DUR:-0.2}"
SOX_SILENCE_ABOVE_THR="${SOX_SILENCE_ABOVE_THR:-0.5%}"
SOX_SILENCE_BELOW_DUR="${SOX_SILENCE_BELOW_DUR:-6.0}"
SOX_SILENCE_BELOW_THR="${SOX_SILENCE_BELOW_THR:-0.1%}"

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

echo "[capture] Starting line-in capture from $CAPTURE_DEV @ ${SAMPLERATE}Hz (gain=$LINEIN_GAIN, gate=${SOX_SILENCE_ABOVE_THR}/${SOX_SILENCE_BELOW_THR} hang=${SOX_SILENCE_BELOW_DUR}s)"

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
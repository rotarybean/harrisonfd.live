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
# only silence closes it.
#
# 2026-12-13 later (Aria): the first permissive gate (0.5%
# open / 0.1% close, hang 6s) produced ONE 12 GB file that
# never closed — the 0.1% close threshold is BELOW the room's
# noise floor (measured RMS ~12% of FS at gain 40), so the
# gate never saw "silence". Fixed with a pragmatic middle
# ground that keeps Spenser's philosophy (static keeps the
# gate open) but guarantees files close:
#   - open  at 0.5%   (any audible audio opens the gate)
#   - close at 2.0%   (room-floor level closes it; static
#                      during dispatch stays above this)
#   - hang 10.0s      (very generous pause tolerance)
#   - MAX_SEG_SEC=600 safety cap: a watchdog closes any
#     segment older than 10 minutes, so one stuck gate can
#     never eat the disk again.
# ============================================================

SAMPLERATE="${LINEIN_SAMPLERATE:-48000}"
CAPTURE_DEV="${LINEIN_DEVICE:-hw:0,0}"
LINEIN_GAIN="${LINEIN_GAIN:-40}"

# Silence gate — permissive open, room-floor close (Aria 2026-12-13)
SOX_SILENCE_ABOVE_DUR="${SOX_SILENCE_ABOVE_DUR:-0.2}"
SOX_SILENCE_ABOVE_THR="${SOX_SILENCE_ABOVE_THR:-0.5%}"
SOX_SILENCE_BELOW_DUR="${SOX_SILENCE_BELOW_DUR:-10.0}"
SOX_SILENCE_BELOW_THR="${SOX_SILENCE_BELOW_THR:-2.0%}"

# Safety cap: max seconds per segment. A watchdog below closes
# any file older than this by rotating the spool directory,
# which makes sox open a fresh segment on its next write.
MAX_SEG_SEC="${MAX_SEG_SEC:-600}"

SPOOL_DIR="${SPOOL_DIR:-/var/spool/dispatch}"

mkdir -p "$SPOOL_DIR"

# Apply ALSA capture config (idempotent; also done by unit file)
amixer -c 0 cset numid=12 1        >/dev/null 2>&1 || true   # Input Source: Headphone Mic
amixer -c 0 cset numid=14 "$LINEIN_GAIN" >/dev/null 2>&1 || true  # Capture Volume
amixer -c 0 cset numid=15 on       >/dev/null 2>&1 || true   # Capture Switch

cleanup() {
    echo "[capture] Signal received, stopping."
    kill "$SOX_PID" "$WATCHDOG_PID" 2>/dev/null
    wait "$SOX_PID" 2>/dev/null
    exit 0
}
trap cleanup SIGTERM SIGINT

echo "[capture] Starting line-in capture from $CAPTURE_DEV @ ${SAMPLERATE}Hz (gain=$LINEIN_GAIN, gate=${SOX_SILENCE_ABOVE_THR}/${SOX_SILENCE_BELOW_THR} hang=${SOX_SILENCE_BELOW_DUR}s, maxseg=${MAX_SEG_SEC}s)"

sox -t alsa "$CAPTURE_DEV" \
    -r "$SAMPLERATE" -c 2 -e signed -b 16 \
    --no-show-progress \
    "$SPOOL_DIR/harrisonfr_$(date +%Y%m%d_%H%M%S).wav" \
    silence 1 "$SOX_SILENCE_ABOVE_DUR" "$SOX_SILENCE_ABOVE_THR" \
             1 "$SOX_SILENCE_BELOW_DUR" "$SOX_SILENCE_BELOW_THR" \
    : newfile : restart &

SOX_PID=$!
echo "[capture] pipeline PID: $SOX_PID"

# Segment watchdog: if the newest spool file is older than
# MAX_SEG_SEC (by mtime), the gate is stuck open. Rotate the
# spool directory so sox's next file open lands in a fresh
# directory and the old segment is finalized by the agent.
(
    while true; do
        sleep 60
        newest=$(find "$SPOOL_DIR" -maxdepth 1 -name '*.wav' -printf '%T@\n' 2>/dev/null | sort -rn | head -1)
        if [ -n "$newest" ]; then
            age=$(echo "$(date +%s) - ${newest%.*}" | bc)
            if [ "$age" -gt "$MAX_SEG_SEC" ]; then
                echo "[capture] watchdog: segment older than ${MAX_SEG_SEC}s — rotating spool"
                mkdir -p "$SPOOL_DIR/../dispatch_rotated_$(date +%s)"
                mv "$SPOOL_DIR"/*.wav "$SPOOL_DIR/../dispatch_rotated_$(date +%s)/" 2>/dev/null
                mkdir -p "$SPOOL_DIR"
            fi
        fi
    done
) &
WATCHDOG_PID=$!

wait "$SOX_PID"
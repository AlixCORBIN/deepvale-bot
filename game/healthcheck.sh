#!/bin/bash
# Sain = écran virtuel, VNC, noVNC et Chromium vivants.
pgrep -x Xvfb >/dev/null || exit 1
xdpyinfo >/dev/null 2>&1 || exit 1
pgrep -x x11vnc >/dev/null || exit 1
pgrep -f websockify >/dev/null || exit 1
[ -e /bridge/control/GOAL_REACHED ] || pgrep -f -- '--user-data-dir=/data/chromium-profile' >/dev/null || exit 1   # objectif atteint : navigateur fermé exprès
pgrep -f guardd.py >/dev/null || exit 1

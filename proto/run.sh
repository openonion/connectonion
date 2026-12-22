#!/bin/bash
# Prototype only: drives the real `co browser` and photographs the tab strip.
OUT=$PWD/shots; mkdir -p $OUT; exec > >(tee $OUT/log.txt) 2>&1
openbox & sleep 1
echo "== Google Chrome"; CO_BROWSER_PROFILE_DIR=/tmp/p-chrome bash proto/scenario.sh chrome
sudo mv /opt/google/chrome /opt/google/chrome-aside
echo "== Chromium"; CO_BROWSER_PROFILE_DIR=/tmp/p-chromium bash proto/scenario.sh chromium

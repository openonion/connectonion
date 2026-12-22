#!/bin/bash
# Prototype only: drives the real `co browser` on Chromium and photographs the tab strip.
set -x
OUT=$PWD/shots; mkdir -p $OUT; exec > >(tee $OUT/log.txt) 2>&1
sudo mv /opt/google/chrome /opt/google/chrome-aside
openbox & sleep 1
shot() { wmctrl -r :ACTIVE: -b add,maximized_vert,maximized_horz; sleep 2; import -window root $OUT/$1.png; }
as() { local who=$1; shift; CO_WHO=$who co browser "$@"; echo "exit $?"; }
as alice tab open pricing-1 --who alice --for "scrape pricing" --needs 10m
as alice -t pricing-1 go_to https://example.com
as alice tab open pricing-2 --who alice --for "scrape pricing" --needs 10m
as alice -t pricing-2 go_to https://www.iana.org/help/example-domains
as bob tab open post --who bob --for "写 LinkedIn 文章" --needs 10m
as bob -t post go_to https://en.wikipedia.org/wiki/Browser_wars
as bob tab open post-refs --who bob --for "写 LinkedIn 文章" --needs 10m
as bob -t post-refs go_to https://en.wikipedia.org/wiki/Chromium_\(web_browser\)
as claude tab open issues --who claude --for "triage GitHub issues" --needs 10m
as claude -t issues go_to https://github.com/openonion/connectonion/issues
as claude tab ls
shot 1-three-tasks
# a page the site opens itself
as alice -t pricing-1 run_page_script "$PWD/proto/open.js"; sleep 3
shot 2-popup-joins-group
as bob tab close --for "scrape pricing"
as alice tab close --for "scrape pricing"; sleep 1
as claude tab ls
shot 3-task-closed
cat ~/.co/browser.log
as alice close
sudo mv /opt/google/chrome-aside /opt/google/chrome
python proto/chrome.py

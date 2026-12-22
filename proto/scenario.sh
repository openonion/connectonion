# usage: scenario.sh <prefix>
OUT=$PWD/shots; P=$1
shot() { wmctrl -r :ACTIVE: -b add,maximized_vert,maximized_horz; sleep 2; import -window root $OUT/$P-$1.png; }
as() { local who=$1; shift; CO_WHO=$who co browser "$@" 2>&1 | grep -v 💡; }
as alice tab open pricing-1 --who alice --for "查竞品价格" --needs 10m
as alice -t pricing-1 go_to https://www.patchright.dev 
as alice tab open pricing-2 --who alice --for "查竞品价格" --needs 10m
as alice -t pricing-2 go_to https://playwright.dev/python/
as bob tab open post --who bob --for "写 LinkedIn 文章" --needs 10m
as bob -t post go_to https://docs.connectonion.com
as bob tab open post-refs --who bob --for "写 LinkedIn 文章" --needs 10m
as bob -t post-refs go_to https://pypi.org/project/connectonion/
as claude tab open issues --who claude --for "整理 GitHub issue" --needs 10m
as claude -t issues go_to https://github.com/openonion/connectonion/issues
shot 1-three-tasks
as alice -t pricing-1 run_page_script "$PWD/proto/open.js"; sleep 3
shot 2-popup-joins-group
as bob tab close --for "查竞品价格"
as alice tab close --for "查竞品价格"; sleep 1
as claude tab ls | tail -8
shot 3-task-closed
as alice close
cat ~/.co/browser.log

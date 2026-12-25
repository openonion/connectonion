r(){ echo; echo "\$ $*"; s=$(date +%s%N); "$@" 2>&1; c=$?; echo "[exit $c, $(( ($(date +%s%N)-s)/1000000 )) ms]"; }
export CO_TIPS=off
r co android devices
r co android open com.android.settings --yes
agent-device session list --json
r co android tap "Network & internet" --yes
r co android back --yes
r co android tap "Search settings" --yes
r co android type "网络" --yes
r co android type "wifi" --into "网络" --enter --yes
r co android screen --device phone > /dev/null
r co android screen --device nophone
r co android screenshot shot.png
r co android open no.such.app --yes
r co android swipe down --yes > /dev/null
r co android home --yes > /dev/null
r co android close
r co android screen --device emulator-5554 > /dev/null
r co android close
r co android close
r co android open com.android.settings --yes > /dev/null
r co android tap "Search settings" --yes > /dev/null
r co android type "secretword" --yes > /dev/null
echo "kept on disk:"; grep -rl secretword ~/.agent-device | sed 's/[0-9a-f]\{20,\}/X/'; r co android close

r(){ echo; echo "\$ $*"; s=$(date +%s%N); "$@"; c=$?; echo "[exit $c, $(( ($(date +%s%N)-s)/1000000 )) ms]"; }
A="agent-device --platform android --session co-android"
r adb devices -l
r agent-device devices --platform android --json
r $A snapshot -i
r $A open
r $A open --json
r $A snapshot -i
r $A apps
r $A open com.android.settings
r $A press "Network & internet" --settle
r $A press "nothing here" --settle
r $A back --settle
r $A scroll down --settle
r $A screenshot out-a.png
r $A home
r $A snapshot -i
r $A open com.android.settings --no-snapshot
r $A press "Search settings" --settle
r $A snapshot -i
r $A type "咖啡 latte"
r $A snapshot -i --json
r $A keyboard enter
r $A press 540 900 --settle
r $A press 540 900 --settle --json
r $A open https://example.com
r $A close
r $A snapshot -i

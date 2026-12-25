now(){ python3 -c 'import time;print(int(time.time()*1000))'; }
r(){ echo; echo "\$ $*"; s=$(now); "$@"; c=$?; echo "[exit $c, $(( $(now)-s )) ms]"; }
sw_vers; xcodebuild -version; sysctl -n hw.ncpu
r xcrun devicectl --version
r xcrun devicectl help device capture
r xcrun devicectl help device capture screenshot
pick(){ xcrun simctl list devices available -j | python3 -c "
import json,sys
d=json.load(sys.stdin)['devices']
print([x['udid'] for k,v in d.items() if '$1' in k for x in v if x['name'].startswith('$2')][-1])"; }
agent-device prepare ios-runner --build-only --platform ios
U=$(pick iOS iPhone); xcrun simctl boot $U; xcrun simctl bootstatus $U -b | tail -1
A="agent-device --platform ios --session co-iphone"
r $A open --udid $U
r $A prepare ios-runner --platform ios --timeout 240000
r $A open com.apple.Preferences
r $A snapshot -i
r $A press "General" --settle
r $A snapshot -i
r $A back --settle
r $A scroll down --settle
r $A home
r $A snapshot -i
r $A close
xcrun simctl shutdown $U
W=$(pick watchOS "Apple Watch"); echo "watch $W"; xcrun simctl boot $W; xcrun simctl bootstatus $W -b | tail -1
A="agent-device --platform ios --session co-watch"
r $A open com.apple.NanoSettings --udid $W
r $A snapshot -i
r $A press "General" --settle
r $A home
r $A screenshot out-w.png
r $A close

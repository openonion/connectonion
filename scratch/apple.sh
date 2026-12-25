r(){ echo; echo "\$ $*"; s=$(python3 -c 'import time;print(int(time.time()*1000))'); "$@"; c=$?; echo "[exit $c, $(( $(python3 -c 'import time;print(int(time.time()*1000))')-s )) ms]"; }
sw_vers; ls /Applications | grep -i xcode; xcodebuild -version
r xcrun devicectl --version
r xcrun devicectl help device
r xcrun devicectl help device capture
r xcrun simctl list devices available
U=$(xcrun simctl list devices available -j | python3 -c "
import json,sys
d=json.load(sys.stdin)['devices']
print(next(x['udid'] for k,v in d.items() if 'iOS' in k for x in v if x['name'].startswith('iPhone')))")
xcrun simctl boot $U; xcrun simctl bootstatus $U -b | tail -1
A="agent-device --platform ios --session co-iphone"
r agent-device devices --platform ios --json
r $A open --udid $U
r $A open com.apple.Preferences --udid $U
r $A snapshot -i
r $A press "General" --settle
r $A back --settle
r $A screenshot out-i.png
r $A home
r $A close

now(){ python3 -c 'import time;print(int(time.time()*1000))'; }
r(){ echo; echo "\$ $*"; s=$(now); "$@" 2>&1; c=$?; echo "[exit $c, $(( $(now)-s )) ms]"; }
agent-device prepare ios-runner --build-only --platform ios
pick(){ xcrun simctl list devices available -j | python3 -c "
import json,sys
d=json.load(sys.stdin)['devices']
print([x['udid'] for k,v in d.items() if '$1' in k for x in v if x['name'].startswith('$2') and 'Pro' not in x['name']][-1])"; }
U=$(pick iOS "iPhone 17"); xcrun simctl boot $U; xcrun simctl bootstatus $U -b | tail -1
agent-device --platform ios --session co-iphone open --udid $U
agent-device --platform ios --session co-iphone prepare ios-runner --platform ios --timeout 240000
r agent-device session list --json
r co iphone open com.apple.Preferences --yes
r co iphone tap "General" --yes
r co iphone back --yes
r co iphone swipe down --yes
r co iphone swipe up --yes
r co iphone tap "Search" --yes
r co iphone type "蓝牙" --yes
r co iphone type "wifi" --enter --yes
r co iphone tap "nothing here" --yes
r co iphone screenshot shot.png
r co iphone home --yes
r co iphone close
r co iphone live
r co watch devices
r co watch screenshot w.png
r xcrun devicectl list devices --json-output list.json; python3 -c "
import json;d=json.load(open('list.json'))['result']['devices'];print(len(d));print(json.dumps(d[0])[:1500])"
sips -Z 700 shot.png --out s.png > /dev/null; sips -s format jpeg -s formatOptions 45 s.png --out s.jpg >/dev/null; echo SHOT; base64 -i s.jpg | fold -w 3000; echo END
xcrun simctl shutdown $U
W=$(pick watchOS "Apple Watch"); echo "watch $W"; xcrun simctl boot $W; xcrun simctl bootstatus $W -b | tail -1
A="agent-device --platform ios --session co-watch"
r $A open com.apple.NanoSettings --udid $W
r $A snapshot -i
r $A press "General" --settle
r $A close

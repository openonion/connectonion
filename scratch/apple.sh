now(){ python3 -c 'import time;print(int(time.time()*1000))'; }
r(){ echo; echo "\$ $*"; s=$(now); "$@" 2>&1; c=$?; echo "[exit $c, $(( $(now)-s )) ms]"; }
export CO_TIPS=off
agent-device prepare ios-runner --build-only --platform ios
U=$(xcrun simctl list devices available -j | python3 -c "
import json,sys
d=json.load(sys.stdin)['devices']
print([x['udid'] for k,v in d.items() if 'iOS' in k for x in v if x['name']=='iPhone 17'][-1])"); xcrun simctl boot $U; xcrun simctl bootstatus $U -b | tail -1
r co iphone devices | cut -c1-600
r co iphone open com.apple.Preferences --yes
co iphone screen > s.txt; ref=$(grep -m1 '\[search\] "Search"' s.txt | cut -d' ' -f1); echo "ref $ref"
r co iphone tap Search --yes
r co iphone tap $ref --yes
r co iphone type "蓝牙" --yes
r co iphone type "wifi" --enter --yes
r co iphone home --yes
r co iphone open com.apple.Preferences --yes > /dev/null
r co iphone screenshot shot.png
r co iphone close
sips -Z 700 shot.png --out s.png > /dev/null; sips -s format jpeg -s formatOptions 45 s.png --out s.jpg >/dev/null; echo SHOT; base64 -i s.jpg | fold -w 3000; echo; echo END
r xcrun devicectl list devices --json-output list.json; python3 -c "
import json;d=json.load(open('list.json'))['result']['devices'];print(len(d));print(json.dumps(d[0])[:1800] if d else '')"
r co iphone live
r co watch devices

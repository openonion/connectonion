now(){ python3 -c 'import time;print(int(time.time()*1000))'; }
r(){ echo; echo "\$ $*"; s=$(now); "$@" 2>&1; c=$?; echo "[exit $c, $(( $(now)-s )) ms]"; }
export CO_TIPS=off
U=$(xcrun simctl list devices available -j | python3 -c "
import json,sys
d=json.load(sys.stdin)['devices']
print([x['udid'] for k,v in d.items() if 'iOS' in k for x in v if x['name']=='iPhone 17'][-1])"); xcrun simctl boot $U; xcrun simctl bootstatus $U -b | tail -1
agent-device devices --platform ios --json > /dev/null
r co iphone open com.apple.Preferences --yes
co iphone screen > s.txt; ref=$(grep -m1 '\[search\] "Search"' s.txt | cut -d' ' -f1); echo "ref $ref"
r co iphone tap $ref --yes
r co iphone type "蓝牙" --yes
co iphone screen > s.txt; grep -i 'search' s.txt; ref=$(grep -m1 -E '\[(search|text-field|textfield)' s.txt | cut -d' ' -f1); echo "ref $ref"
r co iphone type "wifi" --into $ref --enter --yes
r co iphone home --yes
r co iphone close

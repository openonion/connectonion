r(){ echo; echo "\$ $*"; s=$(date +%s%N); "$@"; c=$?; echo "[exit $c, $(( ($(date +%s%N)-s)/1000000 )) ms]"; }
A="agent-device --platform android --session co-android"
ime(){ echo "ime: $(adb shell settings get secure default_input_method)"; }
ime
r $A open com.android.settings --no-test-ime --no-snapshot; ime
r $A press "Search settings" --settle > /dev/null; $A snapshot -i
r $A type "咖啡 latte"; ime
r $A type "plain & \$HOME 'q'"; ime
$A snapshot -i | grep text-field
r $A fill 'role=text-field' "拿铁"; ime
r $A fill 'role=text-field' ""
r $A open --test-ime; ime
r $A open com.android.settings.intelligence --test-ime --no-snapshot; ime
$A snapshot -i
r $A type "咖啡 latte"; ime
$A snapshot -i | grep text-field
r $A close; ime
echo "--- close, ime, type, close, keeping focus"
r $A snapshot -i; ime
r $A close
r $A open --test-ime; ime
r $A type "拿铁"; ime
r $A close; ime
$A snapshot -i | grep text-field
r $A clipboard write "你好"; r adb shell input keyevent 279; $A snapshot -i | grep text-field
r $A --device phone snapshot -i
r $A --device nophone snapshot -i
r agent-device --platform android --session co-android-b snapshot -i
r $A close
echo "--- live"
sudo apt-get install -y -q scrcpy xvfb x11-utils imagemagick > /dev/null 2>&1; scrcpy --version | head -1
Xvfb :7 -screen 0 1280x1024x24 & export DISPLAY=:7; sleep 1
SDL_VIDEODRIVER=x11 scrcpy > scr.log 2>&1 & sleep 8
xwininfo -root -tree | grep -i -E 'SDK|scrcpy'; cat scr.log
r $A open com.android.settings --no-snapshot
r $A press "Network & internet" --settle > /dev/null
import -window root out-live.png; convert out-live.png -resize 25% -quality 40 l.jpg; echo LIVE; base64 -w0 l.jpg; echo; echo END
kill %2; adb kill-server; adb devices; 
adb emu kill; sleep 6
r $A snapshot -i
r agent-device devices --platform android --json

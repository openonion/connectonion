r(){ echo; echo "\$ $*"; s=$(date +%s%N); "$@"; c=$?; echo "[exit $c, $(( ($(date +%s%N)-s)/1000000 )) ms]"; }
r co android devices
r co android screen
r co android open com.android.settings
r co android open com.android.settings --yes
r co android tap "Network & internet" --yes
r co android back --yes
r co android swipe down --yes
r co android swipe up --yes
r co android tap "Search settings" --yes
r co android type "网络" --yes
r co android type 'plain & $HOME "q"' --yes
r co android type "wifi" --into "plain & \$HOME \"q\"" --enter --yes
r co android tap "nothing here" --yes
r co android tap @e99 --yes
r co android screen --device phone
r co android screenshot shot.png; file shot.png
r co android apps; co android apps --all | wc -l
r co android open no.such.app --yes
r co android home --yes
r co android tap "Gallery" --hold --yes
r co android live
r co android close
(Xvfb :7 -screen 0 700x1000x24 > /dev/null 2>&1 &) ; export DISPLAY=:7; sleep 1
sudo apt-get install -y -q scrcpy xvfb imagemagick > /dev/null 2>&1
(Xvfb :7 -screen 0 700x1000x24 > /dev/null 2>&1 &) ; sleep 1
export SDL_RENDER_DRIVER=software
r co android live
r co android open com.android.settings --yes > /dev/null
r co android tap "Network & internet" --yes > /dev/null
sleep 1; import -window root out-live.png; convert out-live.png -resize 60% -quality 45 l.jpg; echo LIVE; base64 -w0 l.jpg | fold -w 3000; echo; echo END
pkill scrcpy; pkill Xvfb
co android close
adb emu kill; sleep 6
r co android screen
r co android devices
r co android live

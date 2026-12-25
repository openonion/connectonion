set -x
echo "=== unit"; python -m pytest tests/unit/test_experimental_screen.py -q --tb=short -n 3 2>&1 | tail -25
echo "=== journey"; CO_SCREEN_E2E=1 python -m pytest tests/e2e/cli/test_screen_journey.py -q -rs --tb=short -p no:cacheprovider 2>&1 | tail -40
mkdir -p out; cd out
open -a TextEdit "$PWD/../README.md"; open -a Calculator; sleep 4
time co screen windows
time co screen shot --window README --output win.png
co screen record --window README --mic --output film.mp4; sleep 5
(co screen record --output x.mp4; echo rc $?)
time co screen stop; co screen stop; ls -la; avmediainfo film.mp4 | grep -i "duration\|dimens\|sound"
co screen record --seconds 10 --output ten.mp4; avmediainfo ten.mp4 | grep -m1 Duration
co screen shot --window 999; echo rc $?
echo "=== kill the recorder"; co screen record --output k.mp4; pkill -KILL -f screen_recorder.py; sleep 1; pgrep -fl "screencapture -x"; co screen record --output k2.mp4; co screen stop; pgrep -fl "screencapture -x"; co screen stop
echo "=== no permission"; sudo tccutil reset ScreenCapture; sleep 1; co screen shot --output none.png; echo rc $?; ls none.png
co screen record --output none.mp4; echo rc $?
sips -Z 400 -s format jpeg win.png --out s1.jpg >/dev/null; qlmanage -t -s 500 -o . film.mp4 >/dev/null; sips -Z 400 -s format jpeg film.mp4.png --out s2.jpg > /dev/null
set +x; echo "B64 win $(base64 -i s1.jpg | tr -d '\n')"; echo "B64 film $(base64 -i s2.jpg | tr -d '\n')"

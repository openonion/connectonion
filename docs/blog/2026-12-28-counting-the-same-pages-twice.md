# Counting the same pages twice

`co rem status` took 44 seconds on a real notebook. That was on a calm machine. On a busy one it ran past our 110 second limit, which is how we noticed.

We expected the new preview to be to blame, so we profiled it beside the older version. Both were slow, in the same places.

The status has a line that says how many pages wait for translation. Further down, a coverage row says how many are translated. Each of them opened every page, split it into sections, and hashed them against the saved translation. The notebook has 1,244 pages that get translated, and the profile shows 2,486 checks. One number is the other subtracted from the total.

Now the pages are checked once per status, and both lines read that count. The card also rebuilt the list of what waits on you, although the night summary had built the same list seconds earlier. It now asks for the shared copy, which is reused as long as the notebook has not changed in between.

Status is still not quick. On the same notebook, building it went from 91 to 69 seconds of processor time, measured once each on a busy machine. The rest is reading every page, and that is a bigger job than this one.

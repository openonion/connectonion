# Three copies of WTF Browser on one Mac

The download finished after the command that asked for it had given up. At 120 seconds, the first navigation timed out. A retry opened Chromium 160. Finder still showed 154.

There were three copies to check. The command launched a private runtime. It also refreshed the copy in /Applications. The copy in the user's Applications folder still opened 154.

We found another surprise when we repeated the upgrade with the old SDK. Even after the signed catalogue listed 160, the SDK asked for 154 by number. Changing that number to 160 would have broken the same command on an Intel Mac. Its newest available build was still 154.

The driver already knew which builds could run on each machine. We let it choose from the signed catalogue at launch. On the same day, it returned 160 for Apple Silicon, 154 for Intel Macs and Windows, and no build for a Mac running an unsupported OS.

The command now counts preparation time separately, up to 15 extra minutes. A slow page still has its usual deadline. After launch, the updater checks both Applications folders. A useful upgrade test starts with both old apps in place and the new download missing.

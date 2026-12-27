# Three copies of WTF Browser on one Mac

The download finished after the command that asked for it had given up. At 120 seconds, the first navigation timed out. A retry opened Chromium 160. Finder still showed 154.

There were three copies to check. The command launched a private runtime. It also refreshed the copy in /Applications. The copy in the user's Applications folder still opened 154.

We found another surprise when we repeated the upgrade with the old SDK. Even after the signed catalogue listed 160, the SDK asked for 154 by number. Changing that number to 160 would have broken the same command on an Intel Mac. Its newest available build was still 154.

The driver already knew which builds could run on each machine. We let it choose from the signed catalogue at launch. On the same day, it returned 160 for Apple Silicon, 154 for Intel Macs and Windows, and no build for a Mac running an unsupported OS.

The command now counts preparation time separately, up to 15 extra minutes. A slow page still has its usual deadline. In 1.9.9a8 the updater checked both Applications folders after launch. A useful upgrade test starts with both old apps in place and the new download missing.

## Why all three copies said 160

After the fix, all three copies reported the same version. A second question came up. Which one did the script open?

The process list pointed at the hidden download directory. The two apps in Finder were copies made after launch. We had fixed the stale version and kept the extra installations.

We moved installation into the driver that checks the download. It verifies the app in Applications against the signed package before opening a paid session. For people without write access there, it uses their own Applications folder. An update now has to wait for an older app to close. We keep the compressed download for repairs.

We repeated the test with two signed copies of 154 and a cached 160 package. The first launch left one installed app. The second launch used the same file and downloaded zero bytes. On the test Mac we checked the process list against the path Finder opened. This time both pointed to `/Applications/WTF Browser.app`.

If a project needs to keep a particular browser build alongside the shared one, it can still give the driver its own home directory.

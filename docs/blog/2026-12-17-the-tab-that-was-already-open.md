# The tab that was already open

With WTF Browser already open on a Mac, `co browser open_browser` waited 120 seconds and timed out. The driver had reached the browser's control port, but `co browser status` still said no page was open, and the message gave no hint of what to do next (#3689).

Part of the cause was a mix-up between two handles. When co attaches to a browser that is already running, Onionwright returns the page that is open plus a separate handle used only to clean up afterwards. co was using that clean-up handle as the place to browse, so commands went to the wrong context.

Now co browses in the open page's own context and keeps the clean-up handle for teardown. It says `Attached to the existing WTF Browser session.` when it joins a browser you already had open, and `Detached from WTF Browser. The app is still open.` when it lets go, so closing co no longer reads as closing your browser.

If the command runs out of time before any WTF Browser context exists, it now says so, and asks you to keep WTF Browser visible and look for its connection approval prompt. We still haven't seen why the handshake was slow, and a successful native approval hasn't been checked yet.

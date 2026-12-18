# The link stuck behind the QR code

Suprovo ran `co auth feishu` somewhere that wasn't a terminal: in the background, with the output going to a log. The command said it was waiting for approval, but the log showed only half a QR code and no link (#2162). Approving needed that link, so the command waited forever for something nobody could do.

The cause was buffering. When stdout isn't a terminal, Python holds output until about 8 KB has piled up. The QR code drawn in block characters is nearly that size on its own, and it was printed first, so the link after it sat in the buffer until the process ended.

Suprovo's PR (#2179) flushed every line and added the code on its own line. We kept the branch and made the change smaller: print the link before the QR code and flush once, just before the wait. The link is already readable the moment the scan starts, and the code is inside the link. The new test reads the output through the same 8 KB buffer while approval is still pending.

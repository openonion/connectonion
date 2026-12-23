# The second file broke the first upload

Drop two reports into a Bot conversation. One is named Report.txt and the other report.txt. They can come from different folders, so both look perfectly ordinary in the picker.

The Host collected them in a dictionary. Two names, two entries. On a case-insensitive Mac volume the first file landed on disk and the second exclusive create failed. The Bot never got the message, yet part of the upload had already been written.

We moved the decision about the whole batch ahead of the first write. We compare normalized names, keep the original spelling for display and count decoded bytes across all files. A test with a 2,999,999-byte file accepts one more byte and rejects two. The limit now has the same meaning no matter how those bytes were encoded.

The filesystem still gets the last word. We simulated running out of space while writing file two. After the failure the private staging directory was gone. That last check matters because even a perfectly valid selection can fail halfway through a write.

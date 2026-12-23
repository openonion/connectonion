# Recipient review · #3914

The synthetic mail review uses a long address and three Cc addresses. No mail was sent.
The original 320px Cc control had 83px for 106px of content. It now fits all 106px.
Mobile navigation hides while editing and returns on blur. Tests also exercise six
recipients, shrinking the window and the fallback for browsers without field sizing.

|Width|Before|After|
|---|---|---|
|320|[Before](before-320.png)|[After](after-320.png)|
|390|[Before](before-390.png)|[After](after-390.png)|
|1280|[Before](before-1280.png)|[After](after-1280.png)|

Run python -m pytest tests/unit/test_rem_reader_audit_fixes.py -k wrapped_recipients.
These are browser screenshots. A physical iPhone keyboard still needs verification.

# Read one source and keep the notebook hidden

Refs #4742. I chose Hide labelled passages on To Do, entered Memory → People → Mara, opened the Sep 22 citation in Insight and revealed one source. Closing the card returned focus to that reference. The privacy control had changed to Show all. The same journey after this change returns to Hide labelled passages.

Use a temporary card for the selected original. The action does not change the stored privacy level or build a thread around the mail. Switching sources or closing the sheet discards it. Public only offers no reveal. WeChat retains its separate restrictions. The two actions have at least 8 px separation per design decision 010.

| Synthetic Chrome snapshot | Previous action | Current action | Selected original |
|---|---|---|---|
| 390 | ![](before-390.png) | ![](after-390.png) | ![](revealed-390.png) |
| 1440 | ![](before-1440.png) | ![](after-1440.png) | ![](revealed-1440.png) |

| Check | Observed before | Expected on return |
|---|---|---|
| Close and reopen after reading mail | Show all | Hide labelled passages, no excerpt |
| Change citation and return | Previous global reveal remains | Each citation requires a deliberate reveal |
| Switch to Public only | Broad reveal action available on an instruction | No reveal or quoted original |

The tests also cover keyboard reveal, a verified adjacent mail thread, reload, a clipped instruction and recovery after changing privacy. Screenshots use invented content. No real mailbox or native device was used.

Independent AI review raised a second-tap risk. On desktop the sender link occupied the old button centre. A status line now holds that space. Chrome hit testing and a second pointer click land on the status at both widths. A fresh reveal is required after changing citations because the prior action was specific to one message. There is no additional confirmation dialog.

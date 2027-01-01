# A task can have two titles

A manager improved a voice task title from “咨询如何精简首页按钮” to “精简首页按钮布局”. Then the phone tried to match the new row against the old title. Both titles were correct at different points in the task.

An interrupted phone needs the title it submitted, the request key and the assigned Bot to reconcile its local copy. The person opening the task wants the shorter title. [The receipt fix](https://github.com/openonion/connectonion/issues/4173) keeps the submitted title stable and lets the manager update the display title.

A second check caught an even shorter race. Editing the task immediately after creation failed because the handoff had already changed its revision. The Host now returns the saved revision after it records the handoff.

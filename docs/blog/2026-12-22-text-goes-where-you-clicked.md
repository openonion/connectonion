# The text goes where you clicked, or nowhere

Issue #2899 was filed because typing in `co browser` landed in another agent's tab. Several agents share one browser. Each has its own tab, but a browser gives keyboard focus to one window at a time. When an agent clicked a field and then typed key by key, another tab could take focus between keys, and the rest of the text went there.

Most typing is now one paste, so that window is small. It still exists, and the paste had its own gap. `keyboard_type` checked whether the focused element's text changed, not whether it was the field the agent had just clicked. If focus had moved, the paste went wherever focus was, or nowhere, and the command still said "Typed".

Two changes close most of this. First, every tab on system Chrome now tells the browser to treat it as focused (CDP `Emulation.setFocusEmulationEnabled`), so a tab in the background keeps its own focus while another agent works. The paid engine is left alone, because its fingerprint is managed separately.

Second, `keyboard_type` now refuses instead of reporting success when the text would not land where the agent meant. If the focused element isn't editable, it says so and types nothing. If the agent's last step on that tab was a click that focused a field, the click leaves a mark on that field, and typing checks that focus is still there. If it moved, the command refuses and says to click again.

The mark is checked only when the click was the step just before typing. After any other step, such as a deliberate Tab to the next field, only the editable check applies. That keeps the check from refusing text the agent meant to put somewhere new. The cost is that it can't catch focus that moved after a screenshot or another step in between.

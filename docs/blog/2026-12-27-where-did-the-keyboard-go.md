# Where did the keyboard go?

I opened Display with Enter on a phone-sized screen. The menu opened but the focus ring stayed around the button above it. Pressing Enter again closed the menu. I wanted to switch from Cover sensitive to Public only.

The menu now puts focus on the selected privacy level. Two Down presses reach Public only from Cover sensitive. Enter applies it. Escape keeps the previous setting. Both paths return to the same Display button.

The [regression test](https://github.com/openonion/connectonion/issues/4711) sends the keys through Chrome. Calling click on the final choice would have hidden the problem.

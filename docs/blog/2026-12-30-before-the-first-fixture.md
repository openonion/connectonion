# Before the first fixture

A test for [#2890](https://github.com/openonion/connectonion/issues/2890) could see a clean environment even when the Python process had already opened the developer's saved keys. I checked the difference by putting a made-up key in a temporary home and watching Python's file-open events from the start of a second pytest run.

The existing fixture removed the value before the test ran. The audit hook counted one read. Importing the SDK at the top of conftest had loaded the file before pytest knew which tests would run.

The initial import now points at an empty settings directory. A selected real_api test loads its settings during setup, when pytest knows it will run. A unit run against the same temporary home counted zero reads. Applications that import the SDK still load their saved settings as before.

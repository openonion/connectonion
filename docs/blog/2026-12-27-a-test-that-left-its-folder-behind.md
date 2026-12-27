# A test that left its folder behind

A small fix for `co announce` went red on GitHub. The two failing tests were about `co setup`, which the fix never touches. Run alone, they passed. On main, the same tests had passed minutes earlier.

The failure text had the answer in it. `co setup` was looking for its profile in a temporary folder named after a QuickBooks test.

Three test files point ConnectOnion at a temporary folder by replacing a function, `global_config_dir`, for as long as a test runs. The replacement is undone afterwards, so it looks safe. But the module behind `co skills` copies that function by name when it is first loaded, and it is loaded only when a command needs it. If that first load happened during a QuickBooks test, the module kept the temporary version for the rest of the run. Every later `co setup` in the same process then used a folder that belonged to someone else.

GitHub splits the test files between machines, so which tests share a process changes with every pull request. That is why main was green and an unrelated change was not.

The setting already had a proper way in: the `AGENT_CONFIG_PATH` environment variable, which is read each time. The three files now set that instead. It is one line in each, and the order of the tests no longer matters.

When a test needs a different setting, use the door the program already has. A replaced function can be copied before you put the old one back.

# What counts as a block

The issue asked for a budget: no page in the REM reader should put more than a set number of things on its first screen. It is an easy rule to agree with and a hard one to test, because a test needs to know what a "thing" is.

Counting elements is useless: a page that reads as calm still has hundreds of them. Counting top-level sections fails the other way: a table of forty rows is one section, and so is a single line of text.

The definition that held up came from asking what the eye groups. A run of like siblings, forty rows or six cards, is one block, because you read it as one list. Anything else is one block, unless it is large and has drawn children, in which case you count the children. Only what is actually on the first screen counts. Under this rule the redesigned Organisations list scores 4 on a desktop and Today scores 13, which matches how the two pages look.

With a definition we could write the measuring script. It opens every place on the rail and one record of each kind, on a desktop and a phone, and reports blocks, controls, elements and the time to become interactive. Then the budgets: 8 blocks for a place, 9 for a record, 80 controls, under a second, under 5,000 elements, no sideways scroll.

The numbers held one surprise. We had expected speed to be the problem. It was not: choosing a place took at most 83 milliseconds on the invented notebooks. The problem was one knowledge entry on a real notebook with 118 controls on its first screen. The cause was its local graph, which drew a link for each of 91 neighbours. The graph now draws the 24 most connected and says how many there are in all. That screen went to 52 controls.

Not every place fits. Today has 13 blocks and the person record has 12, and neither was ours to change in this work. A budget test that fails on day one gets turned off, so the test holds each of those at its measured count in a short list of allowances. A second test fails when a place comes inside the budget and its allowance is still there. The list can only shrink.

It also caught us. Capping the graph added a constant that an older unit test did not know about, and that test failed on three Python versions until its harness declared it.

One caution belongs with the numbers. We set these budgets from the measurements. Nobody with a designer's eye has agreed that 8 is right.

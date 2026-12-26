# The robot that kept driving

*2026-12-25*

ROS 2 has a good command line. An agent can run `ros2 topic list` and `ros2 action send_goal` like anyone else, so our plan for robots was a short page that teaches it to.

First we checked one thing. Agents run commands with a time limit, and when the time is up the command is killed. We put a simulated car in Gazebo, told it to drive with `ros2 topic pub`, and killed the command after two seconds. The car had no reason to stop. It drove on with nobody steering. By our second look it was 2.4 metres further, heading for a red box.

Goals were no better. Press Ctrl-C during `ros2 action send_goal` and it cancels the goal. Kill it the way a time limit does, and the turtle in ROS's own simulator turned all the way to the end.

No page of instructions fixes that, because the agent isn't there any more when it matters. So we wrote `co ros`. It starts a small program next to the robot's ROS and tells it twice a second: still here. When those messages end, the program stops the robot. We killed `co` in the middle of a drive, froze it as a sleeping laptop would, and froze the SSH connection under it. The robot stopped each time, at once after a kill and within three seconds after a freeze.

One mistake of ours is worth passing on. The first `co ros stop` looked for robots for a second and a half. In one run the turtle had not shown up by then, so the command reported success and had never spoken to it. ROS 2 finds its neighbours in rounds, and a missed round costs about three seconds. Now it keeps looking for three and a half, and stops each part the moment it appears.

That is still software on a network. Keep a hand near the real button.

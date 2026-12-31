"""The robot side of co ros (#4201).

ros.py hands this file's text to the Python that ROS 2 uses, which may be on this computer, in a container or on the
robot. It needs that Python and rclpy, never ConnectOnion. One request comes in, one line of JSON goes out.

The robot moves only while the command on the other end lives. That one sends a beat down stdin; when the beats stop,
because it was killed, the network dropped or the laptop went to sleep, this side stops the robot.
"""

import base64
import json
import math
import os
import signal
import sys
import threading
import time

SILENCE = 3.0     # seconds without a beat before the robot is stopped
ANSWER = 5.0      # seconds the robot may take to answer or to appear
GATHER = 3.5      # seconds for the whole robot to show up: most is there at once, a part can take a full 3 s round
RATE = 0.05       # seconds between two speed messages
SPEEDS = ("geometry_msgs/msg/Twist", "geometry_msgs/msg/TwistStamped")


class RosError(Exception):
    """Something the agent can act on, with the command that helps."""

    def __init__(self, message, next_step="co ros --help"):
        super().__init__(message)
        self.next_step = next_step


class Beats:
    """Whether the other end is still there: it sends a beat down stdin, and closes it to ask for a stop."""

    def __init__(self, fd=0):
        self.last = time.monotonic()
        threading.Thread(target=self._listen, args=(fd,), daemon=True).start()

    def _listen(self, fd):
        while os.read(fd, 64):
            self.last = time.monotonic()
        self.stop()

    def stop(self, *_signal):
        self.last = -math.inf

    def alive(self):
        return time.monotonic() - self.last < SILENCE


# -- Messages as JSON ---------------------------------------------------------------

def plain(value, most):
    """A ROS message as JSON values. A long list keeps its first `most` items and says how many there were."""
    if hasattr(value, "get_fields_and_field_types"):
        return {name: plain(getattr(value, name), most) for name in value.get_fields_and_field_types()}
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)  # JSON has no inf or nan, and a laser scan is full of them
    if isinstance(value, (str, bool, int, float)):
        return value
    if hasattr(value, "tolist"):  # numpy and array.array
        value = value.tolist()
    items = list(value)
    if most and len(items) > most:
        return [plain(item, most) for item in items[:most]] + [f"... {len(items)} in all; --full prints them"]
    return [plain(item, most) for item in items]


def pick(message, field):
    """pose.position.x, or ranges.0 for one item of a list."""
    for step in field.split(".") if field else []:
        try:
            message = message[int(step)] if step.isdigit() else getattr(message, step)
        except (AttributeError, IndexError, TypeError):
            names = list(getattr(message, "get_fields_and_field_types", dict)())
            raise RosError(f"The message has no {field}: there is no {step} here"
                           + (f", only {', '.join(names)}." if names else "."), "co ros read <topic>") from None
    return message


# -- What is out there --------------------------------------------------------------

def hidden(name):
    return any(part.startswith("_") for part in name.split("/"))


def spin(node, seconds=RATE):
    import rclpy

    rclpy.spin_once(node, timeout_sec=seconds)


def wait(node, until, seconds):
    """Spin until until() gives something, and return it; or its last answer when the time is up."""
    deadline = time.monotonic() + seconds
    while not (found := until()) and time.monotonic() < deadline:
        spin(node)
    return found


def gather(node):
    """Let every part of the robot announce itself, so that a list is not half of one."""
    wait(node, lambda: False, GATHER)
    others = [name for name in node.get_node_names() if not hidden(name)]
    if not others:
        domain = os.environ.get("ROS_DOMAIN_ID", "0")
        raise RosError(f"ROS 2 runs here, but no robot answers (ROS_DOMAIN_ID={domain}). Start the robot or the "
                       "simulator, on the same network and with the same ROS_DOMAIN_ID.", "co ros topics")


def types_of(node, name):
    return dict(node.get_topic_names_and_types()).get(name)


def topics(node, request):
    gather(node)
    return [{"topic": name, "type": types[0], "publishers": node.count_publishers(name),
             "subscribers": node.count_subscribers(name)}
            for name, types in sorted(node.get_topic_names_and_types()) if not hidden(name)]


def action_types(node):
    """Actions somebody serves. The status topic is published by the server, never by a client."""
    from rclpy.action import get_action_names_and_types

    return {name: types[0] for name, types in get_action_names_and_types(node)
            if node.count_publishers(f"{name}/_action/status")}


def load(kind, name):
    from rosidl_runtime_py import utilities

    try:
        return getattr(utilities, f"get_{kind}")(name)
    except (AttributeError, ModuleNotFoundError, ValueError):
        raise RosError(f"The robot uses {name}, and this ROS 2 does not have that type. Load the robot's own "
                       "workspace (source install/setup.bash) first.", "co ros topics") from None


def actions(node, request):
    gather(node)
    return [{"action": name, "type": kind, "goal": plain(load("action", kind).Goal(), 0)}
            for name, kind in sorted(action_types(node).items())]


# -- Reading ------------------------------------------------------------------------

def next_message(node, topic, seconds):
    from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy

    if not wait(node, lambda: node.count_publishers(topic), seconds):
        if types_of(node, topic):
            raise RosError(f"Nothing publishes on {topic}, so there is nothing to read. Its listeners are waiting for "
                           "commands.", "co ros topics")
        raise RosError(f"There is no topic {topic}.", "co ros topics")
    sources = [info.qos_profile for info in node.get_publishers_info_by_topic(topic)]
    # Ask for no more than every publisher offers, or ROS connects none of them and stays silent.
    reliable = all(source.reliability == ReliabilityPolicy.RELIABLE for source in sources)
    kept = all(source.durability == DurabilityPolicy.TRANSIENT_LOCAL for source in sources)
    quality = QoSProfile(
        depth=1, reliability=ReliabilityPolicy.RELIABLE if reliable else ReliabilityPolicy.BEST_EFFORT,
        durability=DurabilityPolicy.TRANSIENT_LOCAL if kept else DurabilityPolicy.VOLATILE)
    came = []
    node.create_subscription(load("message", types_of(node, topic)[0]), topic, came.append, quality)
    if not wait(node, lambda: came, seconds):
        raise RosError(f"{topic} has {len(sources)} publisher(s), and none sent a message in {seconds:g} seconds. Some "
                       "publish only when something changes, or when the robot is switched on.",
                       f"co ros read {topic} --timeout 30")
    return came[0]


def read(node, request):
    return plain(pick(next_message(node, request["topic"], request["timeout"]), request["field"]), request["most"])


def look(node, request):
    message = next_message(node, request["topic"], request["timeout"])
    kind = type(message).__name__
    if kind not in ("Image", "CompressedImage"):
        raise RosError(f"{request['topic']} sends {kind}, not pictures.", f"co ros read {request['topic']}")
    facts = {name: getattr(message, name) for name in ("format", "encoding", "width", "height", "step")
             if hasattr(message, name)}
    return {**facts, "data": base64.b64encode(bytes(message.data)).decode()}


# -- Moving -------------------------------------------------------------------------

def goal(node, request):
    from rclpy.action import ActionClient
    from rosidl_runtime_py import get_interface_path, set_message_fields

    name = request["action"]
    kind = wait(node, lambda: action_types(node).get(name), ANSWER)
    if not kind:
        raise RosError(f"Nothing serves an action {name}.", "co ros actions")
    action = load("action", kind)
    message = action.Goal()
    try:
        set_message_fields(message, request["goal"])
    except (AssertionError, AttributeError, TypeError, ValueError) as error:
        raise RosError(f"That goal does not fit {kind}: {error}. An empty one is "
                       f"{json.dumps(plain(message, 0))}", "co ros actions") from None
    if not request["yes"]:
        with open(get_interface_path(f"{kind}.action"), encoding="utf-8") as text:
            meaning = text.read().split("\n---")[0].strip()
        return {"action": name, "type": kind, "goal": plain(message, 0), "goal_fields": meaning}

    feedback = []
    client = ActionClient(node, action, name)
    if not client.wait_for_server(ANSWER):
        raise RosError(f"{name} is listed but does not answer.", "co ros actions")
    beats, started = request["beats"], time.monotonic()
    sent = client.send_goal_async(message, feedback_callback=lambda came: feedback.append(came.feedback))
    if not wait(node, sent.done, ANSWER):
        raise RosError(f"{name} did not say whether it took the goal, so it may still start.", "co ros stop")
    handle = sent.result()
    if not handle.accepted:
        raise RosError(f"{name} refused the goal. The robot did not move.", "co ros read /rosout")
    result, ended = handle.get_result_async(), "by itself"
    try:
        while not result.done():
            spin(node)
            del feedback[:-1]
            if not beats.alive():
                ended = "this command was stopped or lost contact, so the robot was asked to cancel"
                break
            if time.monotonic() - started > request["limit"]:
                ended = f"it was not done after {request['limit']:g} seconds, so the robot was asked to cancel"
                break
    finally:
        if not result.done():
            handle.cancel_goal_async()
            wait(node, result.done, ANSWER)
    done = result.done()
    status = {4: "succeeded", 5: "cancelled", 6: "aborted by the robot"}.get(result.result().status) if done else None
    if status == "cancelled" and ended == "by itself":
        ended = "something else cancelled it, such as co ros stop"
    return {"action": name, "status": status or "still moving",
            "ended": ended, "seconds": round(time.monotonic() - started, 1),
            "result": plain(result.result().result, request["most"]) if done else None,
            "last_feedback": plain(feedback[-1], request["most"]) if feedback else None}


def speed(node, kind, forward=0.0, left=0.0, up=0.0, turn=0.0):
    message = load("message", kind)()
    twist = message
    if kind == SPEEDS[1]:
        message.header.stamp = node.get_clock().now().to_msg()
        message.header.frame_id = "base_link"
        twist = message.twist
    twist.linear.x, twist.linear.y, twist.linear.z, twist.angular.z = forward, left, up, turn
    return message


def moving(message):
    twist = getattr(message, "twist", message)
    return any((twist.linear.x, twist.linear.y, twist.linear.z, twist.angular.x, twist.angular.y, twist.angular.z))


def drive(node, request):
    topic, seconds, wanted = request["topic"], request["seconds"], request["speed"]
    if not wait(node, lambda: node.count_subscribers(topic), ANSWER):
        raise RosError(f"Nothing listens on {topic}, so nothing would move.", "co ros topics")
    kind = types_of(node, topic)[0]
    if kind not in SPEEDS:
        raise RosError(f"{topic} takes {kind}, not a speed (Twist).", "co ros topics")
    others = node.count_publishers(topic)
    if not request["yes"]:
        return {"topic": topic, "type": kind, "other_publishers": others}

    stopped = []
    publisher = node.create_publisher(load("message", kind), topic, 1)
    wait(node, publisher.get_subscription_count, ANSWER)
    # Ours are never zero while driving, so a zero is co ros stop, or another program that took over.
    node.create_subscription(load("message", kind), topic,
                             lambda came: None if moving(came) else stopped.append(came), 1)
    beats, started, ended = request["beats"], time.monotonic(), "after the time you gave"
    try:
        while (now := time.monotonic()) - started < seconds:
            if not beats.alive():
                ended = "early: this command was stopped or lost contact"
                break
            if stopped:
                ended = "early: something else sent zero speed, such as co ros stop"
                break
            publisher.publish(speed(node, kind, **wanted))
            while time.monotonic() - now < RATE:
                spin(node, RATE / 5)
    finally:
        halt([(publisher, kind)], node)
    return {"topic": topic, "ended": ended, "seconds": round(time.monotonic() - started, 1),
            "other_publishers": others, "sent_last": "zero speed"}


def halt(publishers, node):
    for _ in range(5):  # a robot on Wi-Fi can miss one
        for publisher, kind in publishers:
            publisher.publish(speed(node, kind))
        time.sleep(RATE)


def stop(node, request):
    """Cancel every goal and send zero speed, to each part of the robot the moment it shows up."""
    from action_msgs.srv import CancelGoal

    asked, publishers, start = {}, {}, time.monotonic()
    while (now := time.monotonic()) - start < GATHER or (
            now - start < GATHER + ANSWER and not all(answer and answer.done() for _, answer in asked.values())):
        spin(node, 0.01)
        for name in action_types(node):
            client, answer = asked.get(name) or (
                node.create_client(CancelGoal, f"{name}/_action/cancel_goal"), None)
            if answer is None and client.service_is_ready():
                answer = client.call_async(CancelGoal.Request())  # no goal named: all of them
            asked[name] = client, answer
        for topic, types in node.get_topic_names_and_types():
            if "cmd_vel" in topic and types[0] in SPEEDS and topic not in publishers \
                    and node.count_subscribers(topic):
                publishers[topic] = node.create_publisher(load("message", types[0]), topic, 1), types[0]
        for publisher, kind in publishers.values():
            publisher.publish(speed(node, kind))
        time.sleep(0.02)
    if not asked and not publishers:
        gather(node)  # says so when there is no robot at all
    replies = {name: answer.result() if answer and answer.done() else None
               for name, (_, answer) in sorted(asked.items())}
    return {"goals_cancelled": {name: len(reply.goals_canceling) for name, reply in replies.items() if reply},
            "zero_speed_sent_to": sorted(publishers),
            "would_not_cancel": [name for name, reply in replies.items()
                                 if reply and reply.return_code == CancelGoal.Response.ERROR_REJECTED],
            "did_not_answer": [name for name, reply in replies.items() if not reply]}


COMMANDS = {"topics": topics, "read": read, "look": look, "actions": actions, "goal": goal, "drive": drive,
            "stop": stop}


def answer(request):
    try:
        import rclpy
        from rclpy.node import Node
        from rclpy.signals import SignalHandlerOptions
    except ImportError as error:
        raise RosError(f"This Python cannot load ROS 2 ({error}). Source /opt/ros/<distro>/setup.bash first.") from None
    request["beats"] = beats = Beats()
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), beats.stop)
    # ROS's own handlers would close the connection before the robot was told to stop.
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    node = Node(f"_co_ros_{os.getpid()}", enable_rosout=False, start_parameter_services=False)
    try:
        return COMMANDS[request["do"]](node, request)
    finally:
        node.destroy_node()
        rclpy.shutdown()


def main():
    try:
        out = {"answer": answer(json.loads(sys.argv[1]))}
    except RosError as error:
        out = {"error": str(error), "next": error.next_step}
    print("\n" + json.dumps({"co_ros": out}), flush=True)


if __name__ == "__main__":
    main()

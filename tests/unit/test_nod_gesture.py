"""What counts as a nod or a shake (#4352). A wrong yes sends an email, so most of these are movements that are not one."""

from math import cos, pi, radians, sin

import pytest

from connectonion.cli.commands.experiments.nod_gesture import measure, recognise

RATE = 25   # samples a second, the slowest that AirPods were reported to send


def head(seconds, pitch=lambda t: 0.0, yaw=lambda t: 0.0, start=100.0):
    """Samples of a head that moves by these functions of time, in degrees, with a little noise."""
    count = int(seconds * RATE)
    return [(start + n / RATE, radians(pitch(n / RATE) + 0.4 * sin(n * 2.1)), radians(yaw(n / RATE) + 0.4 * cos(n * 1.7)))
            for n in range(count)]


def dips(size, period, times, begin=1.0):
    """`times` movements away and back, each taking `period` seconds, then stillness."""
    return lambda t: size * (cos(2 * pi * (t - begin) / period) - 1) / 2 if begin <= t < begin + times * period else 0.0


def waves(size, period, times, begin=1.0):
    """Side to side around the middle: `times` full waves, then stillness."""
    return lambda t: size * sin(2 * pi * (t - begin) / period) if begin <= t < begin + times * period else 0.0


@pytest.mark.parametrize("size, period, times", [(12, 0.6, 1), (20, 0.8, 1), (15, 0.5, 2), (25, 0.7, 3), (30, 1.0, 1)])
def test_a_nod_is_yes_down_or_up_first(size, period, times):
    assert recognise(head(5, pitch=dips(size, period, times))) == "yes"
    assert recognise(head(5, pitch=dips(-size, period, times))) == "yes"


@pytest.mark.parametrize("size, period, times", [(12, 0.6, 1), (20, 0.8, 2), (30, 0.7, 2), (15, 0.5, 3)])
def test_a_shake_is_no(size, period, times):
    assert recognise(head(5, yaw=waves(size, period, times))) == "no"


def test_a_real_nod_moves_a_little_sideways_too():
    assert recognise(head(5, pitch=dips(20, 0.7, 2), yaw=dips(6, 0.7, 2))) == "yes"
    assert recognise(head(5, yaw=waves(20, 0.7, 2), pitch=waves(6, 0.7, 2))) == "no"


def look(size, begin=1.0, move=0.4, hold=1.5):
    def angle(t):
        t -= begin
        return size * max(0.0, min(1.0, t / move, (2 * move + hold - t) / move))
    return angle


NOT_AN_ANSWER = {
    "still": {},
    "looks down at the chopping board and up again": {"pitch": look(-30)},
    "looks down for a moment only": {"pitch": look(-25, hold=0.7)},
    "looks down and stays there": {"pitch": look(-30, hold=60)},
    "looks around slowly": {"yaw": look(50, move=0.8)},
    "glances to the side and back": {"yaw": look(35, move=0.3, hold=0.2)},
    "bends down slowly and gets up": {"pitch": dips(50, 3.0, 1)},
    "chews": {"pitch": lambda t: 2 * sin(2 * pi * 1.5 * t)},
    "walks": {"pitch": lambda t: 2.5 * sin(2 * pi * 1.9 * t), "yaw": lambda t: 3 * sin(2 * pi * 0.95 * t)},
    "nods along to music": {"pitch": lambda t: 10 * sin(2 * pi * 1.6 * t)},
    "nods and shakes at once": {"pitch": dips(35, 0.7, 2), "yaw": waves(20, 0.7, 2)},
    "half a nod": {"pitch": dips(5, 0.6, 2)},
}


@pytest.mark.parametrize("name", NOT_AN_ANSWER)
def test_what_is_not_an_answer(name):
    samples = head(8, **NOT_AN_ANSWER[name])
    # As co nod sees it: more and more of the same movement. It must not be an answer at any moment on the way.
    assert {recognise(samples[:end]) for end in range(0, len(samples) + 1, 5)} == {None}


def test_a_nod_counts_only_once_the_head_is_still_again():
    samples = head(5, pitch=dips(20, 0.8, 1))
    assert recognise(samples[:int(1.9 * RATE)]) is None
    assert recognise(samples[:int(2.8 * RATE)]) == "yes"


def test_a_new_straight_ahead_is_not_a_movement():
    # Reported on macOS: the left-right angle jumps when another app starts Spatial Audio.
    jumps = lambda t: 40.0 if 1.0 <= t < 1.4 or 1.8 <= t < 2.2 else 0.0   # noqa: E731
    assert recognise(head(6, yaw=jumps)) is None
    assert recognise(head(6, yaw=jumps, pitch=dips(20, 0.7, 2, begin=3.0))) == "yes"


def test_a_shake_across_the_half_turn_is_still_a_shake():
    turned = [(t, pitch, (yaw + pi + pi) % (2 * pi) - pi) for t, pitch, yaw in head(5, yaw=waves(20, 0.7, 2))]
    assert max(yaw for _, _, yaw in turned) > 3 and min(yaw for _, _, yaw in turned) < -3
    assert recognise(turned) == "no"


def test_the_first_finished_answer_wins():
    assert recognise(head(8, pitch=dips(20, 0.7, 2, begin=1), yaw=waves(20, 0.7, 2, begin=5))) == "yes"
    assert recognise(head(8, pitch=dips(20, 0.7, 2, begin=5), yaw=waves(20, 0.7, 2, begin=1))) == "no"


def test_measure_says_what_was_seen():
    seen = measure(head(5, pitch=dips(20, 0.8, 1)))
    assert 19 < seen["up_down"]["degrees"] < 22 and len(seen["up_down"]["swings"]) == 2
    assert seen["left_right"]["swings"] == []
    assert measure([])["up_down"] == {"degrees": 0.0, "swings": []}

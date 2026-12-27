"""#3864: the day plan line in co rem status speaks to the owner as "you"."""
from connectonion.rem.day_plan import _to_you


def test_the_two_shapes_of_a_proposal_become_second_person():
    assert _to_you("Corin asked the user to tidy the desk") == "Corin asked you to tidy the desk"
    assert _to_you("The user owes Anselm: add a watchdog") == "You owe Anselm: add a watchdog"
    assert _to_you("The user asked Ellis to call") == "You asked Ellis to call"
    assert _to_you("Ellis is waiting on the user's reply") == "Ellis is waiting on your reply"


def test_a_line_without_the_user_is_unchanged():
    assert _to_you("Send the user manual to the supplier") == "Send the user manual to the supplier"
    assert _to_you("Send the invoice") == "Send the invoice"

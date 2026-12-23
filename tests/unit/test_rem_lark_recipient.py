"""A Lark reply goes only to the person it is for (#3566, point 2).

The search used to send to its first hit, so two colleagues with one name, or
a keyword that matched someone else first, sent the reply to the wrong person.
"""

import pytest

from connectonion.rem import drafts
from connectonion.rem.drafts import RemError


def test_one_hit_is_the_person_searched_for():
    found = {'items': [{'name': 'Mia', 'open_id': 'ou_mia'}]}
    assert drafts._lark_open_id(found, 'mia@example.com') == 'ou_mia'


def test_several_hits_pick_the_one_with_the_drafts_email():
    found = {'items': [{'name': 'Mia Chen', 'open_id': 'ou_other', 'email': 'mia.c@example.com'},
                       {'name': 'Mia', 'open_id': 'ou_mia', 'enterprise_email': 'Mia@Example.com'}]}
    assert drafts._lark_open_id(found, 'mia@example.com') == 'ou_mia'


def test_several_hits_with_no_matching_email_send_to_nobody():
    found = {'items': [{'name': 'Mia', 'open_id': 'ou_first'}, {'name': 'Mia', 'open_id': 'ou_second'}]}
    with pytest.raises(RemError, match='2 people'):
        drafts._lark_open_id(found, 'mia@example.com')


def test_no_hit_says_the_person_was_not_found():
    with pytest.raises(RemError, match='not found in Lark'):
        drafts._lark_open_id({'items': []}, 'mia@example.com')


def test_the_same_user_twice_in_a_result_is_one_person():
    user = {'name': 'Mia', 'open_id': 'ou_mia'}
    assert drafts._lark_open_id({'items': [user], 'more': [dict(user)]}, 'mia@example.com') == 'ou_mia'

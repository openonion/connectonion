"""What the CLI calls free must be what the backend lets a free account call.

After the December 2026 credit farming, oo-api narrowed free access to one
model and retired Gemini 4 (llm/billing.py FREE_MODEL, llm/retired.py):

    co/gemini-3.6-flash        200  (the one free model)
    co/gemini-3.8-flash        403  paid_account_required
    co/llama, co/gemma         403  paid_account_required
    co/gemini-4-hydrogen       410  model_retired, for every account

The client still offered nine "free" models, Hydrogen among them. So a free
user who picked co/gemini-3.8-flash was refused and then told to try Hydrogen,
which no account can call, and a 410 reached the user as raw JSON.
"""

import pytest

from connectonion.core.exceptions import ModelRetiredError, PaidModelRequiredError
from connectonion.core.usage import (
    DEFAULT_MODEL,
    FREE_MANAGED_MODELS,
    PAID_MANAGED_MODELS,
    RETIRED_MANAGED_MODELS,
)


class TestTheLists:

    def test_the_one_free_model_is_the_default(self):
        assert FREE_MANAGED_MODELS == (DEFAULT_MODEL,) == ("co/gemini-3.6-flash",)

    def test_nothing_retired_is_offered(self):
        offered = set(FREE_MANAGED_MODELS) | set(PAID_MANAGED_MODELS)
        assert offered.isdisjoint(RETIRED_MANAGED_MODELS)

    def test_every_gemini_4_name_is_retired(self):
        assert set(RETIRED_MANAGED_MODELS) == {
            "co/gemini-4-carbon", "co/gemini-4-hydrogen", "co/gemini-4-argon",
        }

    def test_the_rest_are_still_offered_to_paying_accounts(self):
        for name in ("co/gemini-3.8-flash", "co/gemini-3.7-flash", "co/llama", "co/gemma"):
            assert name in PAID_MANAGED_MODELS

    def test_nothing_its_provider_shut_down_is_offered(self):
        offered = set(FREE_MANAGED_MODELS) | set(PAID_MANAGED_MODELS)
        assert offered.isdisjoint({"co/gpt-5", "co/o4-mini", "co/claude-sonnet-4"})

    def test_no_name_is_on_both_lists(self):
        assert set(FREE_MANAGED_MODELS).isdisjoint(PAID_MANAGED_MODELS)


@pytest.fixture
def llm():
    from connectonion.core.llm import OpenOnionLLM

    return OpenOnionLLM(api_key="fake_token", model="co/gemini-4-hydrogen")


def _status_error(status, detail):
    import httpx
    import openai

    request = httpx.Request("POST", "https://oo.openonion.ai/v1/chat/completions")
    response = httpx.Response(status, request=request, json={"detail": detail})
    return openai.APIStatusError(f"Error code: {status}", response=response, body={"detail": detail})


class TestARetiredModelSaysWhatToUse:

    @pytest.fixture
    def error(self):
        """A model the server retired after this client was released."""
        from connectonion.core.llm import OpenOnionLLM

        llm = OpenOnionLLM(api_key="fake_token", model="co/gemini-9-old")
        detail = {"error": "model_retired", "event_id": "abc123", "message": "Gemini 4 is discontinued."}

        def send():
            raise _status_error(410, detail)

        with pytest.raises(ModelRetiredError) as excinfo:
            llm._call(send)
        return excinfo.value

    def test_it_names_the_model_and_the_replacement(self, error):
        message = str(error)
        assert "co/gemini-9-old" in message
        assert DEFAULT_MODEL in message
        assert error.replacement == DEFAULT_MODEL

    def test_a_known_retired_model_is_never_sent(self, llm, monkeypatch):
        """Seen live on 2026-12-28: chat completions answers 200, and the notice
        in the message reads like the model's own reply."""
        sent = []
        monkeypatch.setattr(llm.client.chat.completions, "create", lambda **kw: sent.append(kw))
        with pytest.raises(ModelRetiredError, match="co/gemini-3.6-flash"):
            llm.complete([{"role": "user", "content": "hi"}])
        assert sent == []

    def test_it_keeps_the_reference_for_support(self, error):
        assert error.event_id == "abc123"
        assert "abc123" in str(error)

    def test_it_does_not_dump_the_raw_json(self, error):
        assert "'detail'" not in str(error)
        assert "model_retired" not in str(error)

    def test_another_410_is_not_mistaken_for_it(self):
        import openai
        from connectonion.core.llm import OpenOnionLLM

        llm = OpenOnionLLM(api_key="fake_token", model=DEFAULT_MODEL)

        def send():
            raise _status_error(410, {"error": "something_else"})

        with pytest.raises(openai.APIStatusError) as excinfo:
            llm._call(send)
        assert not isinstance(excinfo.value, ModelRetiredError)


class TestARefusedPaidModelOffersOnlyTheFreeOne:

    def test_the_message_names_only_what_works(self):
        from connectonion.core.llm import OpenOnionLLM

        llm = OpenOnionLLM(api_key="fake_token", model="co/gemini-3.8-flash")
        detail = {
            "error": "paid_account_required",
            "message": "Free credits only cover co/gemini-3.6-flash.",
            "model_requested": "gemini-3.8-flash",
            "free_model": "co/gemini-3.6-flash",
        }

        def send():
            raise _status_error(403, detail)

        with pytest.raises(PaidModelRequiredError) as excinfo:
            llm._call(send)
        message = str(excinfo.value)
        assert "co/gemini-3.6-flash" in message
        assert "co/gemini-4-hydrogen" not in message
        assert "co/llama" not in message
        assert "Your balance may be above $0" in message

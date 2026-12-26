"""
Purpose: Class-based trust management with fast rules, LLM fallback, and extensible methods
LLM-Note:
  Dependencies: imports from [dataclasses, pathlib, typing, fast_rules, tools, factory, core.agent, llm_do, pydantic, httpx, address] | imported by [trust/__init__.py, network/host/server.py, network/host/auth.py] | tested via should_allow() calls
  Data flow: TrustAgent(trust, api_key, model) → _load_policy() reads policy file → parse_policy() extracts YAML config + markdown prompt → should_allow(client_id, request) → evaluate_request() runs fast rules → if None: _llm_decide() uses llm_do with structured output → returns Decision(allow, reason, used_llm) | verify_payment() → _verify_transfer_via_api() calls oo-api /api/v1/onboard/verify with JWT auth
  State/Effects: reads policy files from network/trust/policies/{level}.md | delegates to tools.py for file operations (.co/trust/ directory) | _verify_transfer_via_api() makes HTTP calls to oo-api | lazy-loads LLM agent only if needed
  Integration: exposes TrustAgent class with should_allow(), verify_invite(), verify_payment(), promote_to_contact(), promote_to_whitelist(), demote_to_contact(), demote_to_stranger(), block(), unblock(), get_level(), is_admin(), add_admin(), remove_admin() | Decision dataclass with allow, reason, used_llm fields | all methods overridable for custom storage (database, LDAP, etc.)
  Performance: fast rules execute without LLM (instant) | LLM only used if config has 'default: ask' | policy loaded once at init | httpx timeout 10s for API calls | lazy LLM initialization
  Errors: _verify_transfer_via_api() returns False on network/auth errors | llm_do() errors propagate | parse_policy() YAML errors propagate
  ⚠️ Extensible: subclass and override methods for custom storage backends

TrustAgent - A clear, method-based interface for trust management.

Usage:
    from connectonion.network.trust import TrustAgent

    trust = TrustAgent("careful")  # or "open", "strict", or path to policy file

    # Check if request is allowed
    decision = trust.should_allow("client-123", {"prompt": "hello"})
    if decision.allow:
        # process request
    else:
        print(decision.reason)

    # Trust level operations
    trust.promote_to_contact("client-123")
    trust.block("bad-actor", reason="spam")
    level = trust.get_level("client-123")  # "stranger", "contact", "whitelist", "blocked"

    # Admin operations
    trust.is_admin("client-123")
    trust.add_admin("new-admin")

Extensibility:
    Subclass TrustAgent to customize behavior. All methods can be overridden.

    class MyTrustAgent(TrustAgent):
        '''Custom trust with database-backed storage.'''

        def is_admin(self, client_id: str) -> bool:
            '''Check admin from database instead of file.'''
            return self.db.is_admin(client_id)

        def promote_to_contact(self, client_id: str) -> str:
            '''Store contacts in database.'''
            self.db.add_contact(client_id)
            return f"{client_id} promoted to contact."

    # Use custom trust agent
    host(create_agent, trust=MyTrustAgent("careful"))
"""

import logging
from dataclasses import dataclass
from pathlib import Path

from ...core.usage import DEFAULT_MODEL
from ...project import project_co_dir
from .factory import PROMPTS_DIR, TRUST_LEVELS
from .fast_rules import evaluate_request, parse_policy
from .tools import (
    add_admin as _add_admin,
)
from .tools import (
    block as _block,
)
from .tools import (
    demote_to_contact as _demote_to_contact,
)
from .tools import (
    demote_to_stranger as _demote_to_stranger,
)
from .tools import (
    get_level as _get_level,
)
from .tools import (
    get_self_address as _get_self_address,
)
from .tools import (
    record_join as _record_join,
)
from .tools import (
    # Admin functions
    is_admin as _is_admin,
)
from .tools import (
    is_contact as _is_contact,
)
from .tools import (
    is_super_admin as _is_super_admin,
)
from .tools import (
    promote_to_contact as _promote_to_contact,
)
from .tools import (
    promote_to_whitelist as _promote_to_whitelist,
)
from .tools import (
    remove_admin as _remove_admin,
)
from .tools import (
    unblock as _unblock,
)


@dataclass
class Decision:
    """Result of should_allow() check."""
    allow: bool
    reason: str
    used_llm: bool = False


class TrustAgent:
    """
    Trust management with a clear, method-based interface.

    All trust operations in one place:
    - should_allow() - Check if request is allowed (fast rules + LLM fallback)
    - verify_invite() / verify_payment() - Onboarding
    - promote_to_contact() / promote_to_whitelist() - Promotion
    - demote_to_contact() / demote_to_stranger() - Demotion
    - block() / unblock() - Blocking
    - get_level() - Query current level
    - is_admin() / is_super_admin() - Admin checks
    - add_admin() / remove_admin() - Admin management

    Extensibility:
        All methods can be overridden in subclasses for custom storage,
        authentication backends, or business logic. See module docstring.
    """

    def __init__(self, trust: str = "careful", *, api_key: str = None,
                 model: str = DEFAULT_MODEL, co_dir: Path = None,
                 invite_code: str = None, notebook: Path = None):
        """
        Create a TrustAgent.

        Args:
            trust: Trust level ("open", "careful", "strict") or path to policy file
            api_key: Optional API key for LLM (only needed if using 'ask' default)
            model: Model to use for LLM decisions
            co_dir: Project .co directory. Bound at construction so trust state
                does not move with, or disappear with, the process cwd.
            invite_code: Optional in-memory override for this instance.
            notebook: A notebook whose policy files (people/, orgs/, agents/,
                devices/, services/ *.policy.md) say who each counterpart is.
                Without one this agent decides from its own lists alone.
        """
        self.notebook = Path(notebook).resolve() if notebook else None
        self.trust = trust
        self.api_key = api_key
        self.model = model
        self._co_dir = Path(co_dir).resolve() if co_dir else project_co_dir()

        # Load policy and parse config
        self._config, self._prompt = self._load_policy(trust)
        if invite_code is not None:
            invite_code = invite_code.strip()
            if not invite_code:
                raise ValueError("invite_code cannot be empty")
            onboard = dict(self._config.get("onboard") or {})
            onboard["invite_code"] = [invite_code]
            self._config = {**self._config, "onboard": onboard}

        # Lazy-loaded LLM agent (only created if needed)
        self._llm_agent = None

        # Logger for trust events
        self.logger = logging.getLogger(f"connectonion.trust.{trust}")

    def _load_policy(self, trust: str) -> tuple[dict, str]:
        """Load policy file and parse YAML config."""
        # Trust level -> load from network/trust/policies/{level}.md
        if trust.lower() in TRUST_LEVELS:
            policy_path = PROMPTS_DIR / f"{trust.lower()}.md"
            if policy_path.exists():
                text = policy_path.read_text(encoding='utf-8')
                return parse_policy(text, source=str(policy_path))
            return {}, ""

        # File path
        path = Path(trust)
        if path.exists() and path.is_file():
            text = path.read_text(encoding='utf-8')
            return parse_policy(text, source=str(path))

        # Inline policy text
        if trust.startswith('---'):
            return parse_policy(trust)

        # Unknown - empty config
        return {}, ""

    # === Main Decision Method ===

    def should_allow(self, client_id: str, request: dict = None) -> Decision:
        """
        Check if a request should be allowed.

        Runs fast rules first (no LLM). Only uses LLM if config has 'default: ask'.

        Args:
            client_id: The client making the request
            request: Optional request data (may contain invite_code, payment)

        Returns:
            Decision with allow (bool) and reason (str)
        """
        request = request or {}

        # The notebook's index first, for the one answer that must not wait on
        # anything else: blocked there is blocked here, as blocked in this
        # project's own list is blocked whatever the index says.
        indexed = self._indexed_level(client_id)
        if indexed == 'blocked':
            return Decision(allow=False, reason="Denied by fast rules")

        # Fast rules (no LLM)
        result = evaluate_request(self._config, client_id, request, self._co_dir)

        # A level the owner's notebook gives a verified identity admits it where
        # the policy admits that level, exactly as a line in the list would.
        if result != 'allow' and indexed in self._config.get('allow', []) and not self.is_blocked(client_id):
            return Decision(allow=True, reason="Allowed by fast rules")

        if result == 'allow':
            return Decision(allow=True, reason="Allowed by fast rules")
        elif result == 'deny':
            return Decision(allow=False, reason="Denied by fast rules")

        # result is None -> default: ask triggered.
        #
        # Which doors actually open, asked of the one rule that decides it.
        # This used to read the raw config:
        #
        #     if onboard and (onboard.get('invite_code') or onboard.get('payment')):
        #
        # and both shipped values are unexpanded placeholders -- `[$CO_INVITE_CODE]`
        # and `$CO_PAYMENT` -- so both were truthy on an agent with neither set.
        # Every stranger was sent to onboard through nothing, while /info
        # correctly published no way in, and `_llm_decide` below was
        # unreachable: `careful` is the default level, and `default: ask`
        # evaluated by the LLM policy is its whole documented behaviour for
        # strangers.
        #
        # #561 fixed two places that decided this separately; #671 found the
        # advertiser and /info as the third and fourth. This was the fifth.
        from .ws_admin import doors_that_open

        offered = doors_that_open(self._config.get('onboard', {}),
                                  self.get_self_address(), self._co_dir)
        if offered:
            self.logger.info(f"[ONBOARD] Stranger {client_id[:10]}... needs to onboard "
                             f"(methods: {offered['methods']})")
            return Decision(allow=False, reason="Onboard required")

        # A stranger with no door to walk through is refused here, not by a model.
        # _llm_decide is shown the address and the level and nothing else, and
        # for a stranger the level is `stranger` -- there is nothing in front of
        # it to judge, so its answer was always going to be no. Asking anyway
        # cost the owner a model call for every address that knocked, and worded
        # the refusal differently each time. An address that should be admitted
        # is a list entry (`co trust add`), which is deterministic and is the
        # operator's move, so the refusal names it.
        #
        # The LLM stays for what a policy can actually defer on: a known level
        # (a contact, say) that a custom policy does not admit outright.
        # A handoff counterpart exchanges handoff messages through the inbox; using this agent is the
        # operator's `co trust add`, never a model's call (handoff permission audit, 2026-10-14).
        if self.get_level(client_id) in ("stranger", "handoffs"):
            self.logger.info(f"[TRUST] Stranger {client_id[:10]}... refused: no door open")
            return Decision(
                allow=False,
                reason=("not a contact of this agent; its operator can add you "
                        f"with: co trust add {client_id}"),
            )

        self.logger.info(f"[LLM] Evaluating {client_id[:10]}... with LLM")
        return self._llm_decide(client_id, request)

    def _llm_decide(self, client_id: str, request: dict) -> Decision:
        """Use LLM to make trust decision (only for 'ask' cases)."""
        from pydantic import BaseModel

        from ...llm_do import llm_do

        class TrustDecision(BaseModel):
            allow: bool
            reason: str

        # Only facts this agent established for itself. The request body is
        # written by the party being judged, and an authorization decision must
        # not take the subject's own testimony as evidence — the address below
        # is signature-verified at the request boundary, the level comes from
        # this agent's own files.
        #
        # Not "the model would probably see through it". That is a defence
        # whose strength cannot be reasoned about, sitting in front of an agent
        # that runs shell commands and writes files.
        level = self.get_level(client_id)
        prompt = f"""Decide whether to admit this client.

- client_id: {client_id}   (Ed25519 address, signature verified)
- current_level: {level}
{self._node_card(client_id)}
You are not shown what they sent. They wrote it, so it is not evidence about
them. Decide from the identity and the level alone; if that is not enough to
justify admitting them, it is not enough."""

        decision = llm_do(
            prompt,
            output=TrustDecision,
            system_prompt=self._prompt or "You are a trust evaluation agent. Decide if the request should be allowed.",
            api_key=self.api_key,
            model=self.model,
        )

        return Decision(allow=decision.allow, reason=decision.reason, used_llm=True)

    # === Verification (Onboarding) ===

    def verify_invite(self, client_id: str, invite_code: str) -> bool:
        """
        Verify invite code. Promotes to contact if valid, or to the level a one-time invite names (invites.py).

        Args:
            client_id: Client to verify
            invite_code: The invite code provided

        Returns:
            True if valid and promoted, False otherwise
        """
        # Through the same resolver as evaluate_request, because this is the path
        # ONBOARD_SUBMIT actually takes — fixing only the other one would have
        # left the real door open (#561).
        from .fast_rules import _resolve_codes
        valid_codes = _resolve_codes(self._config.get('onboard', {}).get('invite_code', []))
        if invite_code in valid_codes:
            self.promote_to_contact(client_id)
            _record_join(client_id, self._co_dir, "invite code")
            return True
        from . import invites
        invited = invites.redeem(self._co_dir, invite_code)
        if invited is None:
            return False
        if invited["level"] == "whitelist":
            self.promote_to_whitelist(client_id)
        else:
            self.promote_to_contact(client_id)
        _record_join(client_id, self._co_dir,
                     f"one-time {invited['level']} invite" + (f" for {invited['name']}" if invited["name"] else ""))
        return True

    def verify_payment(self, client_id: str, amount: float) -> bool:
        """
        Verify payment via oo-api transfer verification.

        Calls the oo-api to check if client_id transferred at least `amount`
        to this agent's address within the last 5 minutes.

        Args:
            client_id: Client to verify (their address)
            amount: Minimum payment amount required

        Returns:
            True if transfer verified and promoted, False otherwise
        """
        from .fast_rules import _resolve_payment

        # The operator's price, resolved the same way the advertised one is.
        # Two places decide this and they have to agree, or a stranger pays
        # what they were told and is refused.
        min_amount = _resolve_payment(self._config.get('onboard', {}).get('payment'))
        if not min_amount:
            return False

        # `amount` is what the client said they sent. It used to be the number
        # this verified against -- `amount if amount > 0 else required`, and
        # the only caller reaches here when amount > 0, so the operator's price
        # was never the minimum. An agent advertising 10 was opened by a
        # transfer of 0.01 from anyone who sent {"payment": 0.01}: oo-api
        # confirmed it honestly, having been asked about 0.01. A claim about
        # what you paid is not an authorisation to pay it.

        # Get self address (agent's address)
        self_addr = self.get_self_address()
        if not self_addr:
            return False

        # Call oo-api to verify transfer
        if self._verify_transfer_via_api(client_id, self_addr, min_amount):
            self.promote_to_contact(client_id)
            _record_join(client_id, self._co_dir, "payment")
            return True
        return False

    def _verify_transfer_via_api(self, from_addr: str, to_addr: str, min_amount: float) -> bool:
        """Call oo-api to verify a transfer was made."""
        import time

        try:
            import httpx
        except ImportError:
            # Fails closed. This used to return True — a missing dependency
            # admitted anyone who claimed to have paid, which is the one
            # direction this check must never fail in.
            return False

        # The identity this project acts as, for signing the request. Loading
        # the project directory alone returned None for a project with no key
        # of its own, so this gave up before calling oo-api and a stranger who
        # really had transferred the money was refused (#716). That is the
        # configuration both `co init` and `co create` produce.
        from ... import address as addr
        from ...project import project_identity

        keys = project_identity(self._co_dir)
        if not keys:
            return False

        # Use the same origin as auth, models, deploys, and every other client.
        from ...backend import backend_url
        base_url = backend_url()

        # Create signed auth request
        timestamp = int(time.time())
        message = f"ConnectOnion-Auth-{keys['address']}-{timestamp}"
        signature = addr.sign(keys, message.encode()).hex()

        # Get JWT token
        auth_response = httpx.post(
            f"{base_url}/api/v1/auth",
            json={
                # `address.load` has never returned a "public_key"; this raised
                # KeyError on the line below before it could reach the 404 that
                # `/auth` answers. Both had to be wrong for either to hide.
                "public_key": keys['address'],
                "message": message,
                "signature": signature
            },
            timeout=10
        )
        if auth_response.status_code != 200:
            return False

        token = auth_response.json().get('token')
        if not token:
            return False

        # Call verify endpoint
        verify_response = httpx.post(
            f"{base_url}/api/v1/onboard/verify",
            json={
                "from_address": from_addr,
                "min_amount": min_amount
            },
            headers={"Authorization": f"Bearer {token}"},
            timeout=10
        )

        if verify_response.status_code == 200:
            result = verify_response.json()
            return result.get('verified', False)

        return False

    # === Promotion ===

    def promote_to_contact(self, client_id: str) -> str:
        """Stranger -> Contact"""
        return _promote_to_contact(client_id, self._co_dir)

    def promote_to_whitelist(self, client_id: str) -> str:
        """Contact -> Whitelist"""
        return _promote_to_whitelist(client_id, self._co_dir)

    # === Demotion ===

    def demote_to_contact(self, client_id: str) -> str:
        """Whitelist -> Contact"""
        return _demote_to_contact(client_id, self._co_dir)

    def demote_to_stranger(self, client_id: str) -> str:
        """Contact -> Stranger"""
        return _demote_to_stranger(client_id, self._co_dir)

    # === Blocking ===

    def block(self, client_id: str, reason: str = "") -> str:
        """Add to blocklist."""
        return _block(client_id, reason, self._co_dir)

    def unblock(self, client_id: str) -> str:
        """Remove from blocklist."""
        return _unblock(client_id, self._co_dir)

    # === Queries ===

    def get_level(self, client_id: str) -> str:
        """
        Get client's current trust level.

        Returns: "stranger", "contact", "whitelist", or "blocked"

        The higher of this project's lists and the notebook's index, except
        that blocked in either is blocked.
        """
        listed = _get_level(client_id, self._co_dir)
        indexed = {'whitelisted': 'whitelist'}.get(self._indexed_level(client_id), self._indexed_level(client_id))
        if 'blocked' in (listed, indexed):
            return 'blocked'
        order = ('stranger', 'handoffs', 'contact', 'whitelist')
        return max(listed, indexed if indexed in order else 'stranger', key=order.index)

    def is_whitelisted(self, client_id: str) -> bool:
        """Check if client is whitelisted."""
        return self.get_level(client_id) == 'whitelist'

    def is_blocked(self, client_id: str) -> bool:
        """Check if client is blocked."""
        return self.get_level(client_id) == 'blocked'

    def is_contact(self, client_id: str) -> bool:
        """Check if client is a contact."""
        return _is_contact(client_id, self._co_dir) or self._indexed_level(client_id) == 'contact'

    # === The notebook's policy files (DD-082) ===

    def _indexed_level(self, client_id: str) -> str | None:
        """The level the notebook's index gives a verified identity. Never admin: that stays admins.txt."""
        if self.notebook is None:
            return None
        from . import nodes
        level = nodes.level_of(nodes.index(self.notebook), client_id)
        return 'whitelisted' if level == 'admin' else level

    def _node_card(self, client_id: str) -> str:
        """What this side wrote down about the caller, for the model that judges an `ask`."""
        if self.notebook is None:
            return ''
        from . import flow
        briefing = flow.briefing_for(self.notebook, client_id)
        if briefing['node'] is None:
            return '- in the owner\'s notebook: nobody verified as this address\n'
        return (f"- in the owner's notebook: {briefing['node']} ({briefing['kind']})\n"
                f"- open to them: {', '.join(entry['topic'] for entry in briefing['open']) or 'nothing yet'}\n")

    def briefing_for(self, client_id: str) -> dict:
        """What this caller may be given: their level, what is open to them, what is never mentioned."""
        if self.notebook is None:
            return {'node': None, 'kind': 'stranger', 'level': self.get_level(client_id),
                    'max': 'public', 'open': [], 'never': []}
        from . import flow
        return flow.briefing_for(self.notebook, client_id)

    def should_flow(self, what: list, to: list, via: str, *, flow: str = 'tell', judge=None):
        """May `what` go out to `to` by `via`? One row in the flow record, whatever the answer."""
        if self.notebook is None:
            raise ValueError('should_flow needs a notebook: TrustAgent(..., notebook=<path>)')
        from . import flow as flows
        return flows.should_flow(self.notebook, what, to, via, flow=flow, judge=judge)

    # === Answering a question ===

    def answer(self, question: str, options: list, who: str = None, call: tuple = None, level: str = None,
               leave_out: str = None):
        """Yes, no (one of `options`), or ask the owner: a judge.Verdict with the rule it rests on.

        Fast rules first, then the owner's policies read by the provider he chose (judge.py). It asks nobody and
        changes nothing. `who` is whoever wants this, when it is not the owner's own agent. The Host's own address
        is that agent: it counts as an admin on the lists, but it must not approve itself, so the policies decide.
        `call` is (tool, arguments) when the question is whether a tool call may run. `level` is what the Host let
        `who` in as, when it already did: an agent open to everyone lets in people who are on no list. `leave_out` is the
        id of the example under test (examples.py).
        """
        from . import judge
        own = self.get_self_address()
        if who and own and who.strip().lower() == own.strip().lower():
            who = None
        notebook = self.notebook or self._co_dir / 'rem'
        if who:
            listed = self.get_level(who)
            level = 'blocked' if listed == 'blocked' else 'admin' if self.is_admin(who) else level or listed
        return judge.judge(question, list(options), trust=self.trust, prompt=self._prompt, co_dir=self._co_dir,
                           notebook=notebook if notebook.is_dir() else None, who=who, level=level, call=call,
                           leave_out=leave_out)

    def is_stranger(self, client_id: str) -> bool:
        """Check if client is a stranger."""
        return self.get_level(client_id) == 'stranger'

    # === Admin Management ===
    # Instance methods for easy subclass overloading.
    # Override these to customize admin logic (e.g., database-backed, LDAP, etc.)

    def is_admin(self, client_id: str) -> bool:
        """Check if client is an admin. Override for custom admin logic."""
        return _is_admin(client_id, self._co_dir)

    def is_super_admin(self, client_id: str) -> bool:
        """Check if client is super admin (self address). Override for custom logic."""
        return _is_super_admin(client_id, self._co_dir)

    def get_self_address(self) -> str | None:
        """Get self address (super admin)."""
        return _get_self_address(self._co_dir)

    def add_admin(self, admin_id: str) -> str:
        """Add an admin. Super admin only. Override for custom storage."""
        return _add_admin(admin_id, self._co_dir)

    def remove_admin(self, admin_id: str) -> str:
        """Remove an admin. Super admin only. Override for custom storage."""
        return _remove_admin(admin_id, self._co_dir)

    # === Config Access ===

    @property
    def config(self) -> dict:
        """Get the parsed YAML config."""
        return self._config

    @property
    def prompt(self) -> str:
        """Get the markdown prompt (for LLM decisions)."""
        return self._prompt

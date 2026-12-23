# 086: Device trust starts from the device itself and grows only by an owner action

Status: decided (owner, 2026-12-07). Tracked in #3659. Not implemented beyond mailbox discovery (#3668).

## The question

Two devices that share a Gmail or Outlook login find each other's signed cards, and one tap makes them
mine. An invite link joins a device with no shared mailbox. Both answer how a *new* device becomes mine.
Neither said **what the first device's trust rests on**, or **how the inviter checks a one-time invite**
from what it stored.

## The decision

1. **There is no global root and no "first device" record. Every device trusts itself.** The key that
   `co init` made is in that device's own `mine` list from the start.
2. **A device becomes mine only through an owner action on a device that is already mine.** That action
   is the 是我的 tap in that device's Today (mailbox path) or making an invite there (link path). None of
   these is enough alone:
   - a device's own claim;
   - a card in the mailbox;
   - a redeemed link.
3. **The other side follows from a signed statement.** On the mailbox path, B accepts A when A's signed
   card, in the same account, lists B in `mine`. B shows one line afterwards (已和『A』互认) with 不是我的
   as the undo. On the link path, the new device accepts the inviter when the sealed handshake completes
   with a proof the inviter accepted.
4. **Trust spreads only from mine to mine.** A third device learns of a new one from a card signed by a
   device it already trusts. Revoking works the same way in reverse: `not_mine`, a higher `seq`, and the
   same propagation.

## The invite verifier

The first draft had the inviter store only `H(secret)`. That cannot check an HMAC keyed by the secret.
Instead:

- Both sides derive `K = HKDF-SHA256(secret, info="co-device-join/1")`. The proof is
  `HMAC(K, inviter ‖ new address ‖ handshake transcript hash)`, sent inside the sealed channel and checked
  in constant time.
- **K is as sensitive as the secret.** It lives only in device-local state (0600), never in `notebook.db`
  or its `changes`, and so never syncs. It is deleted when the invite is used, expires (15 minutes) or is
  burned (5 failed proofs).
- **Redemption is one conditional write** (`UPDATE … SET used=1 WHERE id=? AND used=0`), so two racing
  redemptions cannot both win. A second redemption is refused and shown in Today with the redeeming
  address.

## Flood bound

A mailbox can hold any number of cards. Discovery keeps at most 10 unanswered device questions. Existing
questions keep their places; extra cards are deferred until a slot frees (#3668).

## Related

#3659, #3668, #3273 (sync), `network/sealed.py` (the handshake), DD-087 (what is and is not synced).

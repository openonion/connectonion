"""
Purpose: Fill in and send one sign-in form in one go, and leave no value behind on the page
LLM-Note:
  Dependencies: imports from [asyncio, time, urllib.parse, _async_browser._complete_cleanup (lazy)] | imported by [cli/browser_agent/vault_fill.py] | tested by [tests/e2e/test_vault_fill_real_browser.py, tests/unit/test_vault_fill.py]
  Data flow: look(page, allowed, account) → what form is there, or LoginError | sign_in(page, allowed, account, secret) → user name (its own page first, if the site has one) → password → submit → wait → empty every field that still holds it → the new address without its query
  State/Effects: types and submits; the caller holds the tab for the whole time, so no other command can look in between
  Errors: LoginError in words that never carry the value; the driver's own errors can quote what was typed, so none is passed on

`allowed(url)` says whether an address is the entry's site. It is asked about the page and about every address
the form sends to, right before typing.
"""

import asyncio
import time
from urllib.parse import quote, quote_plus, urlsplit

TYPING = 5_000   # ms for one field
SENDING = 10.0   # seconds a site gets to react
POLL = 0.25


class LoginError(Exception):
    """Why nothing was filled, or the site didn't take it. Never carries the value."""


# Everything on the page, open shadow roots included.
_WALK = """
const all = [];
const walk = root => { for (const el of root.querySelectorAll('*')) { all.push(el); if (el.shadowRoot) walk(el.shadowRoot); } };
walk(document);
"""

_FIND = "() => {" + _WALK + r"""
    const seen = el => {
        const box = el.getBoundingClientRect(), style = getComputedStyle(el);
        return box.width > 1 && box.height > 1 && style.visibility !== 'hidden' && style.display !== 'none'
            && Number(style.opacity) !== 0 && !el.disabled && !el.readOnly;
    };
    all.forEach(el => el.removeAttribute('data-co-login'));
    const inputs = all.filter(el => el.tagName === 'INPUT' && seen(el));
    const passwords = inputs.filter(el => el.type === 'password');
    if (passwords.length > 1 || passwords.some(el => /new-password/.test(el.autocomplete)))
        return {problem: 'new password'};
    const password = passwords[0] || null;
    const named = el => /\b(username|email)\b/.test(el.autocomplete) || el.type === 'email'
        || /user|e-?mail|login|account/i.test(`${el.name} ${el.id}`);
    let texts = inputs.filter(el => ['text', 'email', 'tel'].includes(el.type));
    if (password) texts = texts.filter(el => el.form === password.form
        && (el.compareDocumentPosition(password) & Node.DOCUMENT_POSITION_FOLLOWING));
    const known = texts.filter(named);
    const user = password ? (known[known.length - 1] || texts[texts.length - 1] || null)
                          : (known.length === 1 ? known[0] : null);
    const last = password || user;
    if (!last) return {problem: 'none'};
    const form = last.form;
    const send = form ? [...form.elements].find(el => el.type === 'submit' && seen(el)) || null : null;
    const to = value => new URL(value || location.href, document.baseURI).href;
    const targets = form ? [to(form.getAttribute('action'))] : [];
    if (send && send.getAttribute('formaction')) targets.push(to(send.getAttribute('formaction')));
    const method = ((send && send.getAttribute('formmethod')) || (form && form.getAttribute('method')) || '').toLowerCase();
    if (password) password.setAttribute('data-co-login', 'password');
    if (user) user.setAttribute('data-co-login', 'user');
    if (send) send.setAttribute('data-co-login', 'send');
    return {problem: '', password: Boolean(password), user: Boolean(user), send: Boolean(send), targets, method,
            filled: user ? user.value : ''};
}"""

# Asked of the page, not of the field: after a new page loads, asking the old field is an error.
_FILLED_FIELD_SHOWS = "() => {" + _WALK + """
    return all.some(el => el.getAttribute('data-co-login') === 'password' && el.getClientRects().length > 0);
}"""

_EMPTY = "secret => {" + _WALK + r"""
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    for (const el of all) {
        el.removeAttribute('data-co-login');
        if (el.tagName !== 'INPUT') continue;
        if (el.value === secret) { set.call(el, ''); el.dispatchEvent(new Event('input', {bubbles: true})); }
        if (el.getAttribute('value') === secret) el.removeAttribute('value');
    }
}"""

_PROBLEMS = {
    "none": "There is no sign-in form on this page. A form inside a frame doesn't work yet. "
            "Next: open the site's sign-in page with co browser -t <tab> go_to <url>",
    "new password": "This form sets a new password, so it is not a sign-in. Nothing was filled.",
}


async def _form(page, allowed) -> dict:
    if not allowed(page.url):
        raise LoginError("The page moved to another site. The password was not filled.")
    form = await page.evaluate(_FIND)
    if form["problem"]:
        raise LoginError(_PROBLEMS[form["problem"]])
    if not all(allowed(target) for target in form["targets"]):
        raise LoginError("This form sends to another site than the one the entry is for. Nothing was filled.")
    if form["password"] and form["method"] == "get":
        raise LoginError("This form would put the password in the page's address. Nothing was filled.")
    return form


async def look(page, allowed, account: str) -> dict:
    """The sign-in form on this page, or a LoginError. Types nothing."""
    form = await _form(page, allowed)
    if form["user"] and not account and not form["filled"]:
        raise LoginError("The form asks for a user name and the entry has none. Nothing was filled.")
    return form


async def _hold(page, mark: str):
    """The field itself, not a way to find it again: after a navigation it is gone and typing fails."""
    return await page.query_selector(f'[data-co-login="{mark}"]')


async def _type(field, value: str, what: str) -> None:
    try:
        await field.fill(value, timeout=TYPING)
    except Exception:  # the driver quotes the value in its message
        raise LoginError(f"The {what} field didn't take it. The site did not get the password.") from None


async def _send(page, form: dict, field) -> None:
    button = await _hold(page, "send") if form["send"] else None
    try:
        if button is not None:
            await button.click(timeout=TYPING, no_wait_after=True)
        else:
            await field.press("Enter", timeout=TYPING, no_wait_after=True)
    except Exception:
        raise LoginError("The sign-in button could not be pressed.") from None


async def _until(done) -> bool:
    deadline = time.monotonic() + SENDING
    while time.monotonic() < deadline:
        try:
            if await done():
                return True
        except Exception:  # the page is between two documents; ask again
            pass
        await asyncio.sleep(POLL)
    return False


async def _asks_password(page) -> bool:
    return (await page.evaluate(_FIND)).get("password", False)


async def _user_name_first(page, allowed, form: dict, account: str) -> dict:
    field = await _hold(page, "user")
    if account:
        await _type(field, account, "user name")
    await _send(page, form, field)
    if not await _until(lambda: _asks_password(page)):
        raise LoginError("The site took the user name and didn't ask for a password. No password was filled.")
    return await _form(page, allowed)


async def sign_in(page, allowed, account: str, secret: str) -> str:
    """Fill and send. Returns the address the page is on afterwards, without its query."""
    from ._async_browser import _complete_cleanup

    form = await look(page, allowed, account)
    if not form["password"]:
        form = await _user_name_first(page, allowed, form, account)
    if form["user"] and account:
        await _type(await _hold(page, "user"), account, "user name")
        form = await _form(page, allowed)
    field = await _hold(page, "password")
    try:
        await _type(field, secret, "password")
        await _send(page, form, field)
        left = await _until(lambda: _gone(page))
        if left:
            await _until(lambda: _loaded(page))
    finally:
        in_address, interrupted = await _complete_cleanup(_leave_nothing(page, secret))
    if interrupted:
        raise asyncio.CancelledError
    if in_address:
        raise LoginError("The site put the password in the page's address. co took it out there, but the site and "
                         "its logs have it. Tell the owner to change this password.")
    if not left or await _still_asks(page):
        raise LoginError("The site still asks for the password, so it didn't sign in. The field was emptied. "
                         "Next: co browser -t <tab> get_text")
    return page.url.split("?", 1)[0].split("#", 1)[0]


async def _gone(page) -> bool:
    return not await page.evaluate(_FILLED_FIELD_SHOWS)


async def _loaded(page) -> bool:
    return await page.evaluate("() => document.readyState !== 'loading'")


async def _still_asks(page) -> bool:
    try:
        return await _asks_password(page)
    except Exception:  # still moving on: it is not the form any more
        return False


async def _leave_nothing(page, secret: str) -> bool:
    """Empty every field that holds the value, in every frame. True when it was in the page's address."""
    for frame in page.frames:
        try:
            await frame.evaluate(_EMPTY, secret)
        except Exception:  # a frame that is loading or gone holds nothing any more
            continue
    parts = urlsplit(page.url)
    shown = f"{parts.query}#{parts.fragment}"
    if not any(form in shown for form in {secret, quote(secret, safe=""), quote_plus(secret)}):
        return False
    await page.evaluate("() => history.replaceState(null, '', location.pathname)")
    return True

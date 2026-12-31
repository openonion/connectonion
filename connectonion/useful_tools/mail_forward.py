"""Turn a mail into its forward. Every part of the original goes along as it came."""
import html
import re
from email import policy
from email.header import decode_header
from email.message import EmailMessage
from email.parser import BytesParser

# Refolding would encode a long Message-ID as if it were text, and rewrite file names.
_AS_IT_CAME = policy.default.clone(refold_source="none")
# Mail labelled with the first is often written in the second, which contains it. Browsers read it so too.
_WIDER_CHARSET = {"gb2312": "gb18030", "gbk": "gb18030", "iso-8859-1": "cp1252", "us-ascii": "utf-8"}


def forward_subject(subject: str) -> str:
    """The subject with one "Fwd:" in front, however often it was forwarded before."""
    chain = re.match(r"(?:(?:re|fwd?)\s*:\s*)*", subject, re.IGNORECASE).group()
    replies = re.sub(r"fwd?\s*:\s*", "", chain, flags=re.IGNORECASE)
    return f"Fwd: {replies}{subject[len(chain):]}".strip()


def forward_message(raw: bytes, note: str) -> EmailMessage:
    """The mail in `raw` with the note and the original's headers above its text, still without recipients.

    Only the text a reader sees first is rewritten. A mail that does not open
    with text, or is signed, stays whole below a text of its own.
    """
    message = BytesParser(policy=_AS_IT_CAME).parsebytes(raw)
    source = {name.lower(): "".join(value.splitlines()) for name, value in message.raw_items()}
    shown = {name: _header_text(source.get(name.lower(), "")) for name in ("From", "Date", "Subject", "To", "Cc")}
    above = "\n".join([*([note.rstrip(), ""] if note.strip() else []),
                       "---------- Forwarded message ---------",
                       *(f"{name}: {value}" for name, value in shown.items() if value), "", ""])

    for name in message.keys():     # the rest is the old envelope: Received, signatures, my own Bcc
        if not name.lower().startswith(("content-", "mime-version")):
            del message[name]
    opening = _opening_texts(message)
    for part in opening:
        _put_above(part, above)
    if not opening:
        original, message = message, EmailMessage(policy=_AS_IT_CAME)
        message.set_content(above)
        message.make_mixed()
        message.attach(original)

    message["Subject"] = forward_subject(shown["Subject"])
    if source.get("message-id"):
        message.set_raw("In-Reply-To", source["message-id"])
        message.set_raw("References", "\n ".join(f"{source.get('references', '')} {source['message-id']}".split()))
    return message


def _decoded(data: bytes, charset: str | None) -> str:
    charset = charset or "us-ascii"
    try:
        return data.decode(_WIDER_CHARSET.get(charset, charset), "replace")
    except (LookupError, UnicodeError):     # a charset nobody knows
        return data.decode("utf-8", "replace")


def _header_text(source: str) -> str:
    """A header as a reader sees it, on one line: a sender's line break must not add a header of its own."""
    # Some mailers split one character over two encoded words; decode_header joins them first.
    pieces = decode_header(source.encode("utf-8", "surrogateescape").decode("utf-8", "replace"))
    return " ".join("".join(piece if isinstance(piece, str) else _decoded(piece, charset)
                            for piece, charset in pieces).split())


def _opening_texts(part) -> list:
    """The text a reader sees first: one part, or its plain and HTML versions. Empty when there is none to edit."""
    if part.is_multipart():
        inside = {"multipart/alternative": part.get_payload(), "multipart/mixed": part.get_payload()[:1],
                  "multipart/related": part.get_payload()[:1]}.get(part.get_content_type(), [])
        return [text for child in inside for text in _opening_texts(child)]
    is_text = part.get_content_type() in ("text/plain", "text/html")
    return [part] if is_text and not part.is_attachment() and not part.get_filename() else []


def _put_above(part, above: str) -> None:
    text = _decoded(part.get_payload(decode=True), part.get_content_charset())
    if part.get_content_subtype() == "html":
        body = re.search(r"<body\b[^>]*>", text, re.IGNORECASE)
        start = body.end() if body else 0
        lines = html.escape(above).replace("\n", "<br>\n")
        text = f"{text[:start]}<div>{lines}</div>{text[start:]}"
    else:
        text = above + text
    flowed = {name: value for name in ("format", "delsp") if (value := part.get_param(name))}
    # set_content drops the Content-ID, by which a multipart/related may name this part.
    part.set_content(text, subtype=part.get_content_subtype(), cid=part["Content-ID"], params=flowed)

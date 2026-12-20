"""Navigation links and change cards must keep their evidence boundaries."""

from datetime import datetime, timezone
from pathlib import Path
import pytest

from connectonion.rem.claim_changes import material_changes
from connectonion.rem.reader import snapshot
from connectonion.rem.reader_model import relationships


@pytest.mark.parametrize("budget", [40_000, 20])
@pytest.mark.parametrize("per_thread,expected", [
    (4, ["beta-1", "alpha-1", "alpha-2", "beta-2"]),
    (1, ["alpha-2", "beta-2"]),
])
def test_later_in_threads_is_oldest_first_before_budget(rem_mail_threads, budget, per_thread, expected):
    from connectonion.rem.reader_model import later_in_threads

    sources = ["gmail:alpha-0", "gmail:beta-0"]
    tails = later_in_threads(rem_mail_threads, sources, budget=budget, per_thread=per_thread)
    assert tails == later_in_threads(rem_mail_threads, sources[::-1], budget=budget, per_thread=per_thread)
    assert tails == later_in_threads(rem_mail_threads, sources + sources, budget=budget, per_thread=per_thread)
    assert [row["timestamp"] for row in tails] == sorted(row["timestamp"] for row in tails)
    assert "".join(row["text"] for row in tails) == "".join(f"Reply {message_id}." for message_id in expected)[:budget]


def test_numbered_card_source_definitions_keep_free_text_and_typed_ids():
    from connectonion.rem.reader_model import SOURCE, source_definitions

    card = 'Business card handed over at the Lantern meetup — photo on 2026-11-01 (https://example.com/card)'
    sources = f'1. {card}\n- [2] gmail:card-followup — 2026-11-02\n\n## Notes\n9. Not a source\n'
    assert {n: value.strip() for n, value in source_definitions(sources)} == {
        '1': card, '2': 'gmail:card-followup — 2026-11-02'}
    assert SOURCE.findall(sources) == [('2', 'gmail:card-followup')]


def test_attachment_citation_with_spaces_reads_current_file_without_claiming_old_capture(tmp_path):
    from connectonion.rem.config import prepare
    from connectonion.rem.files import state_path
    from connectonion.rem.reader_model import cited_context

    prepare(tmp_path)
    source = 'outlook:123456789abc:Returned client agreement.txt'
    path = state_path(tmp_path, 'attachments/outlook/123456789abc/Returned client agreement.txt')
    path.parent.mkdir(parents=True)
    path.write_text('Example Client Ltd is the collaborator.')
    context = cited_context(tmp_path, [{'text': f'## Sources\n- [15] {source} — 2026-04-13'}])
    assert list(context) == [source]
    assert 'Example Client Ltd' in context[source]['excerpt']
    assert 'Original capture time' in context[source]['input_scope']
    assert 'unknown' in context[source]['input_scope']
    assert not context[source].get('captured_at')


def test_pdf_source_preview_reads_only_the_pages_needed(tmp_path, monkeypatch):
    from connectonion.rem.attachments import attachment_context, extract_text
    from connectonion.rem.config import prepare
    from connectonion.rem.files import state_path

    prepare(tmp_path)
    source = 'outlook:123456789abc:terms.pdf'
    path = state_path(tmp_path, 'attachments/outlook/123456789abc/terms.pdf')
    path.parent.mkdir(parents=True)
    path.write_bytes(b'%PDF-1.4\n')
    first = 'First page clause. ' * 500
    calls = []

    class Page(dict):
        def __init__(self, label, body):
            self.label, self.body = label, body

        def extract_text(self):
            calls.append(self.label)
            return self.body

    class Reader:
        def __init__(self, path):
            self.pages = [Page('first', first), Page('second', 'Later clause.')]

    monkeypatch.setattr('pypdf.PdfReader', Reader)
    context = attachment_context(tmp_path, source)
    assert context['excerpt'] == first.strip()[:8000]
    assert context['truncated']
    # Enrich (#2315): a cited document opens from the page.
    assert context['file'] == '/rem/attachment?id=outlook%3A123456789abc%3Aterms.pdf' and context['filename'] == path.name
    assert calls == ['first']
    calls.clear()
    assert extract_text(path, limit=None).endswith('Later clause.')
    assert calls == ['first', 'second']


def test_an_unchanged_attachment_is_extracted_once_per_process(tmp_path, monkeypatch):
    """The live reader rebuilt every PDF preview on each load: 33 PDFs, 66 s on a real notebook."""
    import os
    from connectonion.rem import attachments
    from connectonion.rem.config import prepare
    from connectonion.rem.files import state_path

    prepare(tmp_path)
    source = 'gmail:123456789abc:terms.txt'
    path = state_path(tmp_path, 'attachments/gmail/123456789abc/terms.txt')
    path.parent.mkdir(parents=True)
    path.write_text('Net 30 days.')
    calls = []
    original = attachments.extract_structured_text
    monkeypatch.setattr(attachments, 'extract_structured_text', lambda *a, **k: calls.append(a[0]) or original(*a, **k))
    assert attachments.attachment_context(tmp_path, source)['excerpt'] == 'Net 30 days.'
    assert attachments.attachment_context(tmp_path, source)['excerpt'] == 'Net 30 days.'
    assert len(calls) == 1
    path.write_text('Net 45 days, signed.')
    os.utime(path, ns=(1, 1))
    assert attachments.attachment_context(tmp_path, source)['excerpt'] == 'Net 45 days, signed.'
    assert len(calls) == 2


def test_attachment_citation_rejects_a_linked_attachment(tmp_path):
    from connectonion.rem.attachments import attachment_context
    from connectonion.rem.config import prepare
    from connectonion.rem.files import state_path

    prepare(tmp_path)
    outside = tmp_path / 'outside.txt'
    outside.write_text('Not an archived attachment')
    path = state_path(tmp_path, 'attachments/outlook/123456789abc/linked.txt')
    path.parent.mkdir(parents=True)
    path.symlink_to(outside)
    assert attachment_context(tmp_path, 'outlook:123456789abc:linked.txt') is None
    assert attachment_context(tmp_path, 'outlook:123456789abc:../outside.txt') is None


def test_short_mentions_link_only_when_the_alias_is_unique():
    records = [
        {"path": "people/mara.md", "category": "people", "title": "Mara Ostrowski", "text": "# Mara"},
        {"path": "orgs/fernhill.md", "category": "orgs", "title": "Fernhill Labs", "text": "# Fernhill"},
        {"path": "projects/harbour.md", "category": "projects", "title": "Harbour",
         "text": "# Harbour\nMara met Fernhill about the pilot [1].\n## Sources\n- [1] mail:source — Mara"},
    ]
    links = relationships(records)
    assert {link["path"] for link in links["projects/harbour.md"]} == {"people/mara.md", "orgs/fernhill.md"}
    assert all(link["kind"] == "cited mention" for link in links["projects/harbour.md"])
    records.append({"path": "people/mara-other.md", "category": "people", "title": "Mara Nguyen", "text": "# Mara"})
    links = relationships(records)
    assert {link["path"] for link in links["projects/harbour.md"]} == {"orgs/fernhill.md"}


def test_unicode_case_insensitive_mentions_keep_dotted_and_dotless_i():
    records = [
        {"path": "people/ipek.md", "category": "people", "title": "Ipek Kaya", "text": "# Ipek Kaya"},
        {"path": "projects/pilot.md", "category": "projects", "title": "Pilot",
         "text": "İpek Kaya joined the pilot [1].\n## Sources\n- [1] mail:source — evidence"},
    ]
    assert {link["path"] for link in relationships(records)["projects/pilot.md"]} == {"people/ipek.md"}
    records[1]["text"] = "ıpek Kaya joined the pilot [1]."
    assert {link["path"] for link in relationships(records)["projects/pilot.md"]} == {"people/ipek.md"}


def test_mapped_stubs_keep_explicit_links_without_inventing_prose_relationships():
    records = [
        {"path": "people/mara.md", "category": "people", "title": "Mara Ostrowski", "written": False,
         "text": "# Mara\n\nHarbour was named in metadata. [Fernhill Labs](../orgs/fernhill.md) is linked."},
        {"path": "orgs/fernhill.md", "category": "orgs", "title": "Fernhill Labs", "text": "# Fernhill"},
        {"path": "projects/harbour.md", "category": "projects", "title": "Harbour", "text": "# Harbour"},
    ]
    assert {link["path"] for link in relationships(records)["people/mara.md"]} == {"orgs/fernhill.md"}


@pytest.mark.parametrize("label", ["[sensitive]", "［sensitive］", "[personal]", "［personal］"])
def test_relationship_basis_keeps_privacy_after_its_text_is_clipped(label):
    text = 'Mara Ostrowski discussed confidential background ' + 'detail ' * 40 + label + ' [1].'
    records = [
        {"path": "people/mara.md", "category": "people", "title": "Mara Ostrowski", "text": "# Mara"},
        {"path": "projects/harbour.md", "category": "projects", "title": "Harbour", "text": text},
    ]
    links = relationships(records)
    forward = links['projects/harbour.md'][0]
    reverse = links['people/mara.md'][0]
    assert label not in forward['basis']
    assert forward['private'] and reverse['private']
    records[1]['text'] = 'Mara Ostrowski discussed the public pilot [1].'
    assert not relationships(records)['projects/harbour.md'][0]['private']


def test_relationship_basis_is_clipped_at_a_word_with_an_ellipsis():
    text = "Mara Ostrowski approved the scope and clarified that parity includes the current OIP version " * 3 + "[1]."
    records = [
        {"path": "people/mara.md", "category": "people", "title": "Mara Ostrowski", "text": "# Mara"},
        {"path": "projects/harbour.md", "category": "projects", "title": "Harbour", "text": text},
    ]
    basis = relationships(records)["projects/harbour.md"][0]["basis"]
    assert len(basis) <= 221 and basis.endswith("…")
    assert text.startswith(basis[:-1].rstrip() + " ")


def test_explicit_links_keep_their_own_line_even_after_a_reverse_mention():
    records = [
        {"path": "people/mara.md", "category": "people", "title": "Mara Ostrowski",
         "text": "Harbour is a possible project.\n"},
        {"path": "projects/harbour.md", "category": "projects", "title": "Harbour",
         "text": "Mara is in an old directory.\n"
                 "The pilot involved [our contact](../people/mara.md) [sensitive] [2][2][3].\n"},
    ]
    links = relationships(records)
    assert links == relationships(list(reversed(records)))
    forward = links['projects/harbour.md'][0]
    assert forward['kind'] == 'linked'
    assert forward['basis'].startswith('The pilot involved our contact')
    assert forward['sources'] == ['2', '3'] and forward['private']
    assert forward['via'] == 'projects/harbour.md'
    # The opposite page has its own weaker statement, with its own provenance.
    reverse = links['people/mara.md'][0]
    assert reverse['kind'] == 'mentioned'
    assert reverse['sources'] == [] and not reverse['private']
    assert reverse['via'] == 'people/mara.md'


def test_exact_path_links_include_skills_and_ignore_urls_and_source_trailers():
    records = [
        {"path": "people/mara.md", "category": "people", "title": "Mara Ostrowski",
         "text": "Use [playbook](../skills/catalog/triage.md) [3].\n"
                 "External [guide](https://example.test/projects/harbour.md).\n"
                 "## Sources\n- [3] See [Harbour](../projects/harbour.md)"},
        {"path": "skills/catalog/triage.md", "category": "skills", "title": "Triage",
         "text": "# Triage"},
        {"path": "projects/harbour.md", "category": "projects", "title": "Harbour",
         "text": "# Harbour"},
    ]
    links = relationships(records)
    assert [r['path'] for r in links['people/mara.md']] == ['skills/catalog/triage.md']
    link = links['people/mara.md'][0]
    assert link['kind'] == 'linked' and link['sources'] == ['3']
    incoming = links['skills/catalog/triage.md'][0]
    assert incoming['kind'] == 'linked from'
    assert incoming['via'] == 'people/mara.md' and incoming['sources'] == ['3']


def test_claim_changes_require_a_cited_new_value_and_do_not_count_formatting():
    before = {"people/mara.md": "# Mara\n\n## Facts\n- Role: Partnerships Lead [1]\n- Phone: Unknown\n"}
    after = {"people/mara.md": "# Mara\n\n## Facts\n- Role: partnerships-lead [2]\n- Phone: +64 21 123 [3]\n- Company: Fernhill\n\n## Sources\n- [2] mail:role — role\n- [3] mail:phone — phone\n"}
    changes = material_changes(before, after, ["people/mara.md"])
    assert [(change["field"], change["after"], change["sources"]) for change in changes] == [
        ("phone", "+64 21 123", ["3"])]
    assert material_changes(before, {"people/mara.md": "# Mara\n\n## Facts\n- Phone: +64 21 123 [3]\n"},
                            ["people/mara.md"]) == []


def test_fixture_carries_original_source_and_bounded_conversation(tmp_path, monkeypatch):
    import sys
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures"))
    from rem_reader_notebook import build

    data = snapshot(build(tmp_path / "rem", datetime.now(timezone.utc)))
    context = data["source_context"]["outlook:77c09ad1e3f0"]
    assert "usage export" in context["excerpt"]
    thread = data["conversations"][context["thread"]]
    assert thread["total"] == len(thread["messages"]) == 3
    assert [message["id"] for message in thread["messages"]] == [
        "outlook:e4a2c1907bd3", "outlook:77c09ad1e3f0", "gmail:0f9be4c12a55"]
    assert "outlook:9a03f1c2be77" not in data["source_context"]


def test_project_source_dialog_carries_the_mapped_session_folder(tmp_path, monkeypatch):
    import json
    from connectonion.rem.config import prepare
    from connectonion.rem.files import Notebook, state_path
    from connectonion.rem.project_material import retain_cited_sessions

    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    prepare(tmp_path)
    record, source = 'projects/work.md', 'codex:session:5121301'
    Notebook(tmp_path).write(record, '# Work\n\n## Sources\n- [1] ' + source + ' — 2026-10-01\n')
    retain_cited_sessions(tmp_path, [{'role': 'user', 'source': source,
        'text': 'Research houses', 'timestamp': '2026-10-01T00:00:00Z'}], {source})
    path = state_path(tmp_path, 'projects/work/messages.jsonl')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'source': source, 'cwd': '/work/gtm'}) + '\n')

    context = snapshot(tmp_path)['source_context'][source]
    assert context['excerpt'] == 'Research houses'
    assert context['mapped_session_folder'] == '/work/gtm'


def test_cited_github_original_is_openable_without_rem_db(tmp_path):
    import hashlib
    from connectonion.rem.files import read_json, state_path
    from connectonion.rem.investigate import retain_cited_github
    from connectonion.rem.reader_model import cited_context

    source, created_at = 'github:openonion/connectonion#2346', '2026-10-12T00:00:00Z'
    page = '# Kenji\n\nIssue body [1].\n\n## Sources\n- [1] ' + source + ' — 2026-10-12\n'
    item = {'role': 'github', 'source': source, 'text': ' Issue body ', 'timestamp': created_at}
    ignored = [
        {**item, 'source': 'github:openonion/connectonion#1886'},
        {**item, 'source': 'outlook:123456789abc'},
        {**item, 'source': source + '/invalid'},
        {**item, 'source': 'github:openonion/connectonion#2145', 'role': 'other'},
        {**item, 'source': 'github:openonion/connectonion#2146', 'text': None},
    ]
    cited = {source, *(row['source'] for row in ignored[1:])}
    retain_cited_github(tmp_path, [item, *ignored], cited)
    path = state_path(tmp_path, 'github-sources/' + hashlib.sha256(source.encode()).hexdigest() + '.json')
    assert list(path.parent.iterdir()) == [path]
    assert read_json(path, {}) == {key: item[key] for key in ('source', 'text', 'timestamp')}
    assert not state_path(tmp_path, 'rem.db').exists()
    assert cited_context(tmp_path, [{'text': page}])[source] == {
        'excerpt': 'Issue body', 'truncated': False, 'time': created_at,
        'sender': '', 'thread': '', 'source': 'github', 'input_scope': ''}

    retain_cited_github(tmp_path, [{**item, 'text': 'Updated issue body\n' + 'x' * 40_000}], {source})
    context = cited_context(tmp_path, [{'text': page}])[source]
    assert context['excerpt'].startswith('Updated issue body')
    assert len(context['excerpt']) == 40_000 and context['truncated'] is True
    assert context['time'] == created_at


@pytest.mark.parametrize('saved', [{'source': 'github:other/repo#1', 'text': 'Wrong issue'},
                                  {'source': 'github:openonion/connectonion#2346', 'text': None}])
def test_github_context_rejects_mismatched_or_nontext_originals(tmp_path, saved):
    import hashlib
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.investigate import github_context

    source = 'github:openonion/connectonion#2346'
    path = state_path(tmp_path, 'github-sources/' + hashlib.sha256(source.encode()).hexdigest() + '.json')
    write_json(path, saved)
    assert github_context(tmp_path, source) is None
    assert github_context(tmp_path, source + '/invalid') is None


@pytest.mark.parametrize('save_path', ['accepted_page', 'claim_audit'])
def test_github_original_is_retained_by_page_save_and_claim_audit(tmp_path, save_path):
    from connectonion.rem.config import prepare
    from connectonion.rem.files import Notebook
    from connectonion.rem.project_claim_review import retain_cited_originals
    from connectonion.rem.reader_model import cited_context
    from connectonion.rem.runner import _write_page

    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    source = 'github:openonion/connectonion#2346'
    page = '# Kenji\n\nIssue body [1].\n\n## Sources\n- [1] ' + source + ' — 2026-10-12\n'
    items = [{'role': 'github', 'source': source, 'text': 'Issue body', 'timestamp': '2026-10-12T00:00:00Z'}]
    if save_path == 'accepted_page':
        _write_page(notebook, 'people/kenji.md', page, items)
        page = notebook.read('people/kenji.md')
    else:
        retain_cited_originals(notebook, page, items)
    assert cited_context(tmp_path, [{'text': page}])[source]['excerpt'] == 'Issue body'


def test_hashed_mail_citations_resolve_native_provider_ids_without_migrating_them(tmp_path):
    import hashlib
    from connectonion.rem.config import prepare
    from connectonion.rem.files import atomic_write, state_path, write_json
    from connectonion.rem.mail_archive import message_path
    from connectonion.rem.reader_model import cited_context
    from connectonion.rem.store import refresh

    prepare(tmp_path)
    native = 'native/provider-message-id'
    source = 'outlook:' + hashlib.sha256(native.encode()).hexdigest()[:12]
    write_json(message_path(tmp_path, 'outlook', native), {'id': native, 'provider': 'outlook', 'body': 'I accept the credits.'})
    inventory = {'type': 'mail', 'source': 'outlook', 'id': native, 'from': 'me@owner.example',
                 'to': ['alex@example.org'], 'date': '2026-09-30T10:00:00+00:00', 'subject': 'Offer'}
    import json
    atomic_write(state_path(tmp_path, 'source-inventory.jsonl'), json.dumps(inventory) + '\n')
    refresh(tmp_path)
    context = cited_context(tmp_path, [{'text': '## Sources\n- [1] ' + source}])
    assert context[source]['excerpt'] == 'I accept the credits.'
    assert context[source]['sender'] == 'me@owner.example'
    assert context[source]['thread']


def test_mail_source_dialog_keeps_a_reply_request_beyond_the_old_preview_limit(tmp_path):
    import hashlib
    from connectonion.rem.config import prepare
    from connectonion.rem.files import atomic_write, state_path, write_json
    from connectonion.rem.mail_archive import message_path
    from connectonion.rem.reader_model import cited_context
    from connectonion.rem.store import refresh

    prepare(tmp_path)
    native = 'long-reply-request'
    source = 'outlook:' + hashlib.sha256(native.encode()).hexdigest()[:12]
    body = 'Background. ' * 700 + 'Please reply with the proposed time.'
    write_json(message_path(tmp_path, 'outlook', native), {'id': native, 'provider': 'outlook', 'body': body})
    import json
    atomic_write(state_path(tmp_path, 'source-inventory.jsonl'), json.dumps({
        'type': 'mail', 'source': 'outlook', 'id': native, 'from': 'alex@example.org',
        'date': '2026-09-30T10:00:00+00:00', 'subject': 'Next meeting'}) + '\n')
    refresh(tmp_path)

    context = cited_context(tmp_path, [{'text': '## Sources\n- [1] ' + source}], budget=200_000)[source]
    assert context['excerpt'] == body
    assert not context['truncated']


def test_an_empty_retained_calendar_reply_keeps_its_header_evidence(tmp_path):
    import hashlib
    from connectonion.rem.config import prepare
    from connectonion.rem.mail_archive import retain_message
    from connectonion.rem.reader_model import cited_context
    from connectonion.rem.store import refresh

    prepare(tmp_path)
    row = {'id': 'empty-acceptance', 'from': 'me@owner.example', 'to': ['events@example.org'],
           'cc': [], 'date': '2026-08-28T23:34:32Z', 'subject': 'Accepted: Workshop',
           'thread_id': 'calendar-thread'}
    raw = 'From: me@owner.example\nTo: events@example.org\nSubject: Accepted: Workshop\nDate: 2026-08-28T23:34:32Z\n\n--- Email Body ---\n\n'
    retain_message(tmp_path, 'outlook', row, raw, fetched_at='2026-10-02T10:00:00Z')
    refresh(tmp_path)
    source = 'outlook:' + hashlib.sha256(row['id'].encode()).hexdigest()[:12]
    context = cited_context(tmp_path, [{'text': '## Sources\n- [1] ' + source}])[source]
    assert context['body_empty'] and context['excerpt'] == '' and not context['truncated']
    assert context['subject'] == row['subject']
    assert datetime.fromisoformat(context['time']) == datetime.fromisoformat(row['date'].replace('Z', '+00:00'))
    assert context['participants']['from'] == row['from']
    assert context['participants']['to'] == row['to']
    assert context['captured_at'] == '2026-10-02T10:00:00Z'


def test_hashed_mail_citation_rejects_a_body_pointer_for_a_different_native_id(tmp_path):
    import sqlite3
    from connectonion.rem.config import prepare
    from connectonion.rem.files import state_path
    from connectonion.rem.reader_model import cited_context
    from connectonion.rem.store import refresh
    prepare(tmp_path)
    refresh(tmp_path)
    with sqlite3.connect(state_path(tmp_path, 'rem.db')) as db:
        db.execute("insert into messages (id, source, body_path) values (?, ?, ?)",
                   ('outlook:wrong-id', 'outlook', 'mail/messages/outlook/123456789abc0000.json'))
    assert cited_context(tmp_path, [{'text': '## Sources\n- [1] outlook:123456789abc'}]) == {}


@pytest.mark.parametrize('saved_provider,saved_id', [('outlook', 'different-native'), ('gmail', 'native')])
def test_mail_citation_rejects_mismatched_snapshot_identity(tmp_path, saved_provider, saved_id):
    import hashlib, json
    from connectonion.rem.config import prepare
    from connectonion.rem.files import atomic_write, state_path, write_json
    from connectonion.rem.mail_archive import message_path
    from connectonion.rem.reader_model import cited_context
    from connectonion.rem.store import refresh
    prepare(tmp_path)
    write_json(message_path(tmp_path, 'outlook', 'native'), {
        'provider': saved_provider, 'id': saved_id, 'body': 'Another message, not the cited original.'})
    atomic_write(state_path(tmp_path, 'source-inventory.jsonl'), json.dumps({
        'type': 'mail', 'source': 'outlook', 'id': 'native', 'date': '2026-09-30T10:00:00Z'}) + '\n')
    refresh(tmp_path)
    source = 'outlook:' + hashlib.sha256(b'native').hexdigest()[:12]
    assert cited_context(tmp_path, [{'text': '## Sources\n- [1] ' + source}]) == {}


def test_claim_rewordings_set_aside_source_qualifications_and_added_words():
    from connectonion.rem.claim_changes import _same
    unchanged = [
        ("ConnectOnion Python project", "ConnectOnion Python project (README and manifest)"),
        ("2026-10-14", "2026-10-14 (user input and release commit)"),
        ("Stable 1.9.2 in the supplied README and manifest", "Stable 1.9.2 (README and manifest)"),
        ("Stable 1.9.2 per the manifest", "Stable 1.9.2"),
        ("Stable 1.9.2 according to README", "Stable 1.9.2"),
        ("ConnectOnion project", "The ConnectOnion Python project"),
        ("Partnerships Lead", "partnerships-lead"),
    ]
    for old, new in unchanged:
        assert _same(old, new), (old, new)
    for old, new in [("Stable 1.9.1", "Stable 1.9.2"), ("waiting on Liesel", "waiting on you"),
                     ("Python project", "project Python"), ("waiting waiting", "waiting")]:
        assert not _same(old, new), (old, new)


@pytest.fixture
def cited_session(tmp_path):
    """Invented session: its late messages must never replace a cited early turn."""
    import json
    import sqlite3
    from connectonion.rem.config import prepare
    from connectonion.rem.files import state_path
    from connectonion.rem.store import refresh

    prepare(tmp_path)
    refresh(tmp_path)
    path = state_path(tmp_path, 'projects/fiction/messages.jsonl')
    path.parent.mkdir(parents=True)
    messages = [{'source': f'codex:fiction:{i}', 'text': f'Example turn {i}'} for i in range(24)]
    messages[4]['text'] = '[personal] Excluded example'
    messages[6]['text'] = '［sensitive］ Excluded example'
    path.write_text(''.join(json.dumps(row) + '\n' for row in messages))
    with sqlite3.connect(state_path(tmp_path, 'rem.db')) as db:
        for i, message in enumerate(messages):
            db.execute('insert into messages (id, source, thread, sender, time, subject, body_path, body_line) '
                       'values (?, ?, ?, ?, ?, ?, ?, ?)',
                       (message['source'], 'codex', 'session:codex:fiction', 'people/owner.md',
                        f'2026-10-01T10:{i:02}:00Z', 'projects/fiction.md',
                        'projects/fiction/messages.jsonl', i + 1))
    return tmp_path


def test_cited_conversations_window_is_around_each_verified_citation(cited_session):
    from connectonion.rem.reader_model import cited_conversations

    thread = 'session:codex:fiction'
    contexts = {f'codex:fiction:{i}': {'thread': thread} for i in (5, 18)}
    result = cited_conversations(cited_session, contexts, private=True)[thread]
    assert [message['id'] for message in result['messages']] == [
        f'codex:fiction:{i}' for i in [3, 4, 5, 6, 7, 16, 17, 18, 19, 20]]
    assert result['windows']['codex:fiction:5'] == [f'codex:fiction:{i}' for i in range(3, 8)]
    assert result['cited_ids'] == ['codex:fiction:5', 'codex:fiction:18']
    assert result['total'] == 24
    assert {m['sender'] for m in result['messages']} == {'You'}


def test_cited_conversations_exclude_private_neighbors_and_unverified_threads(cited_session):
    from connectonion.rem.reader_model import cited_conversations

    thread = 'session:codex:fiction'
    result = cited_conversations(cited_session, {'codex:fiction:5': {'thread': thread}})[thread]
    assert [m['id'] for m in result['messages']] == [f'codex:fiction:{i}' for i in (3, 5, 7)]
    assert result['windows']['codex:fiction:5'] == [f'codex:fiction:{i}' for i in (3, 5, 7)]
    assert cited_conversations(cited_session, {'codex:missing:5': {'thread': thread}}) == {}
    assert cited_conversations(cited_session, {'codex:fiction:5': {'thread': 'session:other'}}) == {}
    assert cited_conversations(cited_session, {'codex:fiction:4': {'thread': thread}}) == {}


def test_hashed_mail_conversation_window_keeps_the_native_cited_id(tmp_path):
    import hashlib
    from connectonion.rem.config import prepare
    from connectonion.rem.files import atomic_write, state_path, write_json
    from connectonion.rem.mail_archive import message_path
    from connectonion.rem.reader_model import cited_context, cited_conversations
    from connectonion.rem.store import refresh
    import json

    prepare(tmp_path)
    native = 'fiction/provider-message'
    source = 'outlook:' + hashlib.sha256(native.encode()).hexdigest()[:12]
    write_json(message_path(tmp_path, 'outlook', native),
               {'id': native, 'provider': 'outlook', 'body': 'Example agreement.'})
    atomic_write(state_path(tmp_path, 'source-inventory.jsonl'), json.dumps({
        'type': 'mail', 'source': 'outlook', 'id': native, 'from': 'Nora <nora@example.test>',
        'to': ['owner@example.test'], 'date': '2026-10-01', 'subject': 'Example'}) + '\n')
    refresh(tmp_path)
    contexts = cited_context(tmp_path, [{'text': '## Sources\n- [1] ' + source}])
    conversation = cited_conversations(tmp_path, contexts)[contexts[source]['thread']]
    assert conversation['cited_ids'] == ['outlook:' + native]
    assert conversation['windows'][source] == ['outlook:' + native]


def test_short_mail_citations_resolve_fast_on_a_real_sized_store(tmp_path):
    """#3106: approving a Send took 8-24 s and opening a talk ~10 s. Both build Today's queue, which resolved each
    short citation (gmail:<12 hex>) by fetching every message of that provider and hashing every id again: 1,249
    lookups x ~430 rows = 534k sha256 calls on the owner's notebook. One index per connection answers them all."""
    import hashlib
    import sqlite3
    import time
    from connectonion.rem.reader_model import _cited_row
    db = sqlite3.connect(tmp_path / "rem.db")
    db.row_factory = sqlite3.Row
    db.execute("create table messages (id text primary key, source text, thread text, sender text, recipients text, "
               "time text, subject text, body_path text, body_line integer)")
    ids = [f"gmail:m{n:05d}" for n in range(3000)]
    digest = {i: hashlib.sha256(i.removeprefix("gmail:").encode()).hexdigest() for i in ids}
    db.executemany("insert into messages (id, source, body_path) values (?, 'gmail', ?)",
                   [(i, f"mail/messages/gmail/{digest[i]}.json" if n % 3 else None) for n, i in enumerate(ids)])
    wanted = [f"gmail:{digest[i][:12]}" for i in ids[:1500]]
    started = time.perf_counter()
    found = [_cited_row(db, source) for source in wanted]
    elapsed = time.perf_counter() - started
    assert [row["id"] for row in found] == ids[:1500]  # the same rows the scan found
    assert _cited_row(db, "gmail:ffffffffffff") is None and _cited_row(db, ids[7])["id"] == ids[7]
    assert elapsed < 1.0, f"{elapsed:.2f}s for 1,500 short citations"


def test_a_cited_mail_whose_body_was_not_kept_still_says_who_when_and_what(tmp_path):
    """rc34 hunt: person and organisation citations opened 'REM did not keep a copy' for mail REM had indexed, with
    sender, subject and time, but whose body it never archived. The owner's reader gets that header; a model's
    audit (private=False) and a page with no row still get nothing."""
    import sqlite3
    from connectonion.rem.config import prepare
    from connectonion.rem.files import state_path
    from connectonion.rem.reader_model import cited_context
    from connectonion.rem.store import refresh

    prepare(tmp_path)
    refresh(tmp_path)
    with sqlite3.connect(state_path(tmp_path, 'rem.db')) as db:
        db.execute('insert into messages (id, source, thread, sender, recipients, time, subject, body_path) values (?, ?, ?, ?, ?, ?, ?, ?)',
                   ('gmail:kept-header-only', 'gmail', 'gmail:t1', 'Mara <mara@fernhill.example>', 'you@example.com',
                    '2026-09-20T09:00:00Z', 'Pilot usage export', None))
    records = [{'text': '## Sources\n- [1] gmail:kept-header-only — usage export\n- [2] gmail:never-indexed — gone\n'}]
    found = cited_context(tmp_path, records, private=True)
    card = found['gmail:kept-header-only']
    assert card['subject'] == 'Pilot usage export' and card['sender'].startswith('Mara')
    assert card['time'] == '2026-09-20T09:00:00Z' and card['body_empty'] is True and card['excerpt'] == ''
    assert 'gmail:never-indexed' not in found
    assert 'gmail:kept-header-only' not in cited_context(tmp_path, records, private=False)


def test_a_relation_cards_basis_drops_its_citation_with_the_space_before_it():
    """«at Fernhill [1].» reads «at Fernhill.» on a related-page card, never «at Fernhill .» (rc36 dates fixer)."""
    from connectonion.rem.reader_model import _relation

    card = _relation("people/wren.md", "orgs/fernhill.md", "- Wren runs the venue at [Fernhill](../orgs/fernhill.md) [1] [2].", "linked")
    assert card["basis"] == "Wren runs the venue at Fernhill."
    assert card["sources"] == ["1", "2"]


def test_relationship_scan_skips_absent_names_before_literal_search(monkeypatch):
    from connectonion.rem import reader_model

    scans = []

    class Prose(str):
        def casefold(self):
            return Prose(super().casefold())

        def __contains__(self, item):
            if len(item) >= 4:
                scans.append(item)
            return super().__contains__(item)

    sub = reader_model.re.sub
    def marked(pattern, replacement, text, *args, **kwargs):
        result = sub(pattern, replacement, text, *args, **kwargs)
        return Prose(result) if text == 'Only Harbour.' else result

    monkeypatch.setattr(reader_model.re, 'sub', marked)
    rows = [{'path': f'projects/{n}.md', 'category': 'projects', 'title': f'{n:04d} pilot',
             'text': '', 'written': False} for n in range(100)]
    rows += [{'path': 'projects/h.md', 'category': 'projects', 'title': 'Harbour', 'text': ''},
             {'path': 'sessions/s.md', 'category': 'sessions', 'title': 'Call', 'text': 'Only Harbour.'}]
    assert relationships(rows)['sessions/s.md'][0]['path'] == 'projects/h.md'
    assert len(scans) <= 1


@pytest.mark.parametrize('name,mention', [
    ('Ipek Tan', 'İpek Tan'), ('Ipek Tan', 'ıpek tan'), ('Dılara Sen', 'Dilara Sen'),
    ('STEM Project', 'ſtem project'), ('North.Star', 'NORTH.STAR'), ('蓝色工作计划', '蓝色工作计划'),
    ('(North)', '(north)'), ('ABCD', 'ABCD'),
])
def test_relation_candidates_preserve_visible_evidence(name, mention):
    rows = [{'path': 'projects/p.md', 'category': 'projects', 'title': name, 'text': ''},
            {'path': 'sessions/s.md', 'category': 'sessions', 'title': 'Call',
             'text': f'[external](https://example.org/{name})\n🧅 {mention} [sensitive] [1]'}]
    link, = relationships(rows)['sessions/s.md']
    assert link['path'] == 'projects/p.md'
    assert link['kind'] == 'cited mention' and link['private']

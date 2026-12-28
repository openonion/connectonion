"""Map observed mail domains into unverified organization candidates; no model."""

import re
from urllib.parse import urlsplit

from .scan import personal_mailbox


def _domain(address: str) -> str:
    if address.count('@') != 1:
        return ''
    local, domain = address.rsplit('@', 1)
    domain = domain.casefold().rstrip('.')
    labels = domain.split('.')
    if not local or len(labels) < 2 or not all(
            re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in labels):
        return ''
    return '' if personal_mailbox(domain) else domain


# Second-level labels under a country code: unsw.edu.au and example.co.uk are the
# organisation, not edu.au or co.uk. No suffix list ships with the package; these
# cover the mail a real notebook carries, and a miss only leaves a subdomain its
# own page, as before.
SECOND_LEVEL = frozenset({'com', 'net', 'org', 'edu', 'gov', 'co', 'ac', 'id', 'asn', 'or', 'ne', 'go', 'gen'})


def organisation(domain: str) -> str:
    """The registrable domain a mail domain belongs to: accounts.google.com -> google.com."""
    labels = domain.split('.')
    keep = 3 if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in SECOND_LEVEL else 2
    return '.'.join(labels[-keep:])


LEGAL_SUFFIX = re.compile(r'\b(?:pty|ltd|limited|inc|llc|corp|co|gmbh)\b\.?', re.I)


# Code, package and hosting platforms: a project's Website on one of these is
# where the project lives, not a company the owner owns (#2615 review).
PLATFORMS = frozenset({'github.com', 'github.io', 'gitlab.com', 'bitbucket.org', 'vercel.app', 'netlify.app',
                       'pages.dev', 'herokuapp.com', 'pypi.org', 'npmjs.com', 'huggingface.co', 'readthedocs.io',
                       'gitbook.io', 'notion.site', 'substack.com', 'medium.com', 'apple.com', 'google.com'})


UNKNOWN_DOMAIN = '## Domains\n- Unknown\n'


def _names(lines: list[str]) -> set:
    names = set()
    for line in lines:
        line = re.sub(r'\[(\d+)\]', '', re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', line))
        names |= {re.sub(r'[^a-z0-9]', '', LEGAL_SUFFIX.sub('', part).casefold()) for part in re.split(r'[;,/]', line)}
    return names - {'', 'unknown'}


def _website_hosts(page: str) -> set:
    hosts = set()
    for website in re.findall(r'^- Website: (.+)$', page, re.M):
        website = re.sub(r'\[([^\]]+)\]\(([^)]*)\)', r'\2', website).strip(' `').split()[0]
        host = urlsplit(website if '://' in website else '//' + website).hostname
        if host:
            hosts.add(organisation(host.rstrip('.')))
    return hosts


def own_company(domain: str, owner_page: str, project_pages: list[str], owner_addresses=()) -> bool:
    """The owner's company: named on the owner's page, or an owned project's that the owner writes from.

    A sending address alone is not ownership (a university, an employer), and a
    project's Organisation or Website alone is not either: a client project names
    its client, and a project's Website may be github.com or vercel.app (#2615).
    """
    org = organisation(domain.casefold().rstrip('.'))
    # University and mailbox addresses cannot establish company ownership, even in a mistaken page field.
    if personal_mailbox(org) or {'edu', 'ac'}.intersection(org.split('.')) or org in PLATFORMS:
        return False
    label = org.split('.')[0]
    if label in _names(re.findall(r'^- (?:Company|Signing entity): (.+)$', owner_page, re.M)):
        return True
    sends = org in {organisation(d) for d in map(_domain, owner_addresses) if d}
    if not sends:
        return False
    return any(label in _names(re.findall(r'^- Organisation: (.+)$', page, re.M)) or org in _website_hosts(page)
               for page in project_pages)


def _pages_by_domain(notebook) -> dict:
    """Which page each domain is on. A written page cites its domains (`- example.com [1]`), and those count:
    of 23 pages with a domain on the owner's notebook, the plain form alone found one (#3229)."""
    from .investigate import org_domains
    existing = {}
    for record in notebook.list('orgs'):
        for domain in org_domains(notebook.read(record)):
            existing.setdefault(domain, record)
    return existing


def _name_domains(notebook, people: list[dict]) -> None:
    """Give an organisation page its mail domain when the name says which it is: `# Example`, example.com (#3229).

    A page made from someone's career line has a name and no domain, so the company's own mail never reached
    it, and one person writing from the domain would have made a second page. Only a name that fits one page
    and one domain counts; two of either is a question, not an answer."""
    from .map import RELAY
    known = {organisation(domain) for domain in _pages_by_domain(notebook)}
    pages, domains = {}, {}
    for record in notebook.list('orgs'):
        text = notebook.read(record)
        title = re.search(r'^# (.+)$', text, re.M)
        names = _names([title[1]]) if title and UNKNOWN_DOMAIN in text else set()
        if len(names) == 1:
            pages.setdefault(*names, set()).add(record)
    for person in people:
        domain = organisation(_domain(str(person.get('address', ''))))
        if domain and domain not in known and not RELAY.search('x@' + domain):
            domains.setdefault(re.sub(r'[^a-z0-9]', '', domain.split('.')[0]), set()).add(domain)
    for name in sorted(pages.keys() & domains.keys()):
        if len(name) >= 4 and len(pages[name]) == len(domains[name]) == 1:
            (record,), (domain,) = pages[name], domains[name]
            page = notebook.read(record).replace(UNKNOWN_DOMAIN, f'## Domains\n- {domain}\n', 1)
            notebook.write(record, page.replace('## Uncertainties\n', '## Uncertainties\n'
                           f'- {domain} is taken from mail whose domain carries this name; not verified.\n', 1))


def map_orgs(notebook, people: list[dict], started: str, days: int, record_for,
             owner: dict | None = None) -> tuple[list[dict], list[str]]:
    """One candidate per organisation someone with a page writes from; no model.

    A company's sending and login subdomains are the company (#1844): on the
    owner's map accounts.google.com and ad.unsw.edu.au were organisations of
    their own. A domain only notice senders use gets no page -- 35 of 272 real
    organisations were login and mailer domains that nobody wrote from. Nor
    does one whose every correspondent is automated or one-way: lu.ma got a
    page from sign-in codes and registrations alone (2026-10-20).
    """
    _name_domains(notebook, people)
    existing = _pages_by_domain(notebook)
    groups = {}
    for person in people:
        domain = _domain(str(person.get('address', '')))
        if domain:
            group = groups.setdefault(organisation(domain), {'domains': set(), 'contacts': set(), 'talks': False})
            group['domains'].add(domain)
            if person.get('record'):   # a notice sender has no page to link to
                group['contacts'].add(person['record'])
                group['talks'] |= not (person.get('automated_hint') or person.get('one_way'))
    owner_page = notebook.read(owner['record']) if owner and notebook.exists(owner['record']) else ''
    project_pages = [notebook.read(p) for p in notebook.list('projects')]
    for domain in map(_domain, (owner or {}).get('addresses', [])):
        if domain:
            group = groups.setdefault(organisation(domain), {'domains': set(), 'contacts': set(), 'talks': False})
            group['domains'].add(domain)
    groups = {key: group for key, group in groups.items()
              if own_company(key, owner_page, project_pages, (owner or {}).get('addresses', [])) or (group['contacts'] and group['talks'])}
    rows, created = [], []
    for domain, group in sorted(groups.items()):
        contacts, domains = group['contacts'], sorted(group['domains'] | {domain})
        record = next((existing[d] for d in [domain, *domains] if d in existing), None) \
            or record_for('orgs', domain, domain)
        rows.append({'domain': domain, 'record': record, 'people': sorted(contacts), 'domains': domains,
                     **({'own': True} if own_company(domain, owner_page, project_pages, (owner or {}).get('addresses', [])) else {}),
                     'classification': 'domain candidate; organization identity unverified'})
        if not notebook.stub_org(record, domain, domains, sorted(contacts)):
            continue
        page = notebook.read(record)
        page = page.replace('## Who they are\n- Unknown — not investigated yet',
                            '## Who they are\n- Domain candidate; organization identity unverified. [1]')
        page = page.replace('## People here\n', '## People here\n'
                            '- Observed correspondents using this domain; not evidence of employment. [1]\n')
        page = page.replace('## Uncertainties\n- Unknown — not investigated yet',
                            '## Uncertainties\n- Organization name, ownership and contact roles are unverified. '
                            'A domain can represent a service or personal site. Subdomains are merged into '
                            'their registrable domain; other domains are not.\n- Unknown — not investigated yet')
        page = page.replace('- (none yet)', f'- [1] Enumeration metadata in .state/map.json; observed {started}; '
                            f'{days}-day window; email-domain association only, not verified organization membership.')
        notebook.write(record, page)
        created.append(record)
    return rows, created

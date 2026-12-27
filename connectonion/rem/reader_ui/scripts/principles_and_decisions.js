// Principles, Decisions, Opportunities, Works and Devices (#3095): every place the rail shows has its own page.
// The owner: "Principles, decisions, they don't even have the page", and what there was read as one generic
// list. A principle is a card you can read whole; a decision opens in place under its project; the rest are one
// row system (name, one sentence, a date in words). An empty place says what it will hold and what fills it.
Object.assign(UI.zh, {
  "From {n} decisions": "出自 {n} 项决定", "From 1 decision": "出自 1 项决定",
  "No project": "未归入项目", "Decided {date}": "{date} 决定",
  "Chosen": "选择", "Why": "为什么", "What it cost": "代价", "Principle": "原则", "Source": "来源",
  "Your words": "你的原话", "Open the full page →": "打开完整页面 →",
  "{n} decisions": "{n} 项决定", "1 decision": "1 项决定",
  "People will hold a page for everyone you write to: who they are to you and what is open between you.": "「人物」会为每一位与你往来的人留一页：对方是谁，你们之间还有什么没了结。",
  "Organisations will hold the companies, schools and teams your people belong to.": "「组织」会收下你身边的人所属的公司、学校和团队。",
  "Projects will hold what you are building: where each one stands and what moved last.": "「项目」会收下你在做的事：每一件进行到哪里，最近动了什么。",
  "Devices will hold the machines your agents run on and what each one is for.": "「设备」会收下智能体运行的每一台机器，以及它各自的用途。",
  "Knowledge will hold how things work, what went wrong and why, and the methods that worked.": "「知识」会收下事情的原理、出过的问题及其原因，还有行之有效的方法。",
  "Decisions will hold each question you settled: what you chose, why, and what it cost.": "「决定」会收下你定下来的每一个问题：选了什么，为什么，付出了什么。",
  "Principles will hold the reasons that keep coming back, each drawn from at least three decisions.": "「原则」会收下反复出现的理由，每一条至少出自三项决定。",
  "Skills will hold what your agents can do and how often each skill is used.": "「技能」会收下智能体会做的事，以及每项技能的使用频率。",
  "Opportunities will hold what you could do next and have not committed to.": "「机会」会收下你接下来可以做、但尚未承诺的事。",
  "Works will hold the reusable things you made and where each one lives.": "「作品」会收下你做出的可复用成果，以及它们各自放在哪里。",
  "It fills from your agent sessions when you run": "运行下面的命令后，它会从你的智能体会话里整理出来",
  "It fills from your mail, chats and files when you run": "运行下面的命令后，它会从你的邮件、聊天和文件里整理出来",
  "It fills on REM's nightly run, or when you run": "REM 每晚运行时会填上它，你也可以现在运行",
  "It fills from your installed skills when you run": "运行下面的命令后，它会从你已安装的技能里整理出来"
});

// Devices keeps the list #3542 gave it: its rows carry each machine's policy and the services close it.
const LISTED_PLACES = ["opportunities", "works"];
const DESIGNED_PLACES = ["principles", "decisions", ...LISTED_PLACES];
// What each place will hold, and the one command that fills it. The sentences are whole so they translate whole.
const PLACE_HOLDS = {
  people: ["People will hold a page for everyone you write to: who they are to you and what is open between you.", "investigate"],
  orgs: ["Organisations will hold the companies, schools and teams your people belong to.", "investigate"],
  projects: ["Projects will hold what you are building: where each one stands and what moved last.", "investigate"],
  devices: ["Devices will hold the machines your agents run on and what each one is for.", "sync"],
  knowledge: ["Knowledge will hold how things work, what went wrong and why, and the methods that worked.", "catchup --only abstract"],
  decisions: ["Decisions will hold each question you settled: what you chose, why, and what it cost.", "catchup --only abstract"],
  principles: ["Principles will hold the reasons that keep coming back, each drawn from at least three decisions.", "catchup --only abstract"],
  skills: ["Skills will hold what your agents can do and how often each skill is used.", "map-skills"],
  opportunities: ["Opportunities will hold what you could do next and have not committed to.", "sync"],
  works: ["Works will hold the reusable things you made and where each one lives.", "sync"]
};
const PLACE_FILLS = {
  "catchup --only abstract": "It fills from your agent sessions when you run",
  investigate: "It fills from your mail, chats and files when you run",
  sync: "It fills on REM's nightly run, or when you run",
  "map-skills": "It fills from your installed skills when you run"
};

// One empty state for every place: what it will hold, how it fills, and the command as text you can copy by
// hand. The .place-empty-run slot is where #3086's run button goes; nothing is built into it here.
function placeEmpty(c) {
  const [holds, command] = PLACE_HOLDS[c] || [];
  if (!holds) return emptyState("No pages yet");
  return el("section", { class: "place-empty reader-empty", "data-place": c }, [
    el("span", { class: "place-empty-mark" }, [icon(placeIcon(c))]),
    el("p", { class: "place-empty-lead", text: t(holds) }),
    el("p", { class: "place-empty-how" }, [t(PLACE_FILLS[command]), " ", el("code", { class: "place-command reader-inset", text: "co rem " + command })]),
    el("div", { class: "place-empty-run", "data-command": command })]);
}
function placeIcon(c) {
  return CATEGORY_ICON[c] || ({ people: "users", orgs: "building-2", projects: "folder", skills: "zap" })[c] || "doc";
}
function placeHead(c, count) {
  return el("div", { class: "category-head" }, [el("h1", { text: label(c) }), count ? el("span", { class: "mono", text: String(count) }) : null]);
}
function placeView(c) {
  const main = document.getElementById("main"), items = listRows(c);
  const body = !items.length ? placeEmpty(c) : c === "principles" ? principleCards(items) : c === "decisions" ? decisionList(items) : placeList(items);
  // Principles says once what a card would otherwise repeat: how much was read and that the result is inferred (#3588).
  const note = c === "principles" && items.length ? el("p", { class: "principles-note", text: principlesNote() }) : null;
  main.replaceChildren(el("section", { class: "place place-" + c }, [placeHead(c, items.length), note, body]));
}

// Every page a text links to, as notebook paths: [name](../decisions/x.md) from where it is written, or [[decisions/x.md]].
function pageLinks(text, from) {
  const found = [], link = /\[([^\]]+)\]\(([^)\s]+?\.md)(?:#[^)]*)?\)|\[\[\s*([^\]|#]+?\.md)\s*(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]/g;
  for (const m of String(text || "").matchAll(link)) {
    found.push(m[2] ? { path: resolve(from, m[2]), label: m[1] } : { path: m[3].replace(/^(?:\.\.?\/)+/, ""), label: m[4] || "" });
  }
  return found;
}
function pageSection(r, name) {
  for (const part of String(r.text || "").replace(COMMENT, "").split(/^(?=## )/m).slice(1)) {
    const end = part.indexOf("\n"), title = (end < 0 ? part : part.slice(0, end)).slice(3).trim();
    if (name.test(title)) return end < 0 ? "" : part.slice(end + 1).trim();
  }
  return "";
}

// A principle page (rem-abstract): the sentence, the reason it keeps coming back, "Drawn from:" and the decisions
// that produced it, then when to reach for it.
function principleDecisions(r) {
  const decisions = new Map();
  for (const item of entryOf(r).sections.flatMap(section => section.drawn)) {
    const links = pageLinks(item, r.path);
    if (!links.length) decisions.set(item, { name: item });
    for (const { path, label } of links) {
      const record = byPath(path);
      if (record && record.category !== "decisions") continue;
      decisions.set(record?.path || path, { r: record, name: record ? pageName(record) : label || path });
    }
  }
  return [...decisions.values()];
}
function principleCards(items) {
  const cards = items.map(r => ({ r, from: principleDecisions(r) }));
  cards.sort((a, b) => b.from.length - a.from.length || a.r.title.localeCompare(b.r.title));
  return el("ol", { class: "place-cards" }, cards.map(principleCard));
}
function principleAttribution(r, disclosure) {
  const [count, ...dates] = principleStandingParts(r);
  const standing = el("span", { class: "place-from-n", text: count });
  if (!dates.length) return standing;
  if (!disclosure) standing.append(" · " + dates.join(" · "));
  else standing.append(el("span", { class: "place-evidence-dates" }, dates.flatMap((date, i) => [
    el("span", { class: i ? "" : "place-date-separator", text: " · " }), el("span", { class: "place-date", text: date })])));
  return standing;
}
function principleCard({ r, from }, i) {
  const compact = !document.documentElement.dataset.skin;
  const parts = entryOf(r).sections, reason = principleLead(parts[0]?.text.split(/\n\s*\n/)[0] || "");
  const reach = parts.find(s => s.reach)?.reach;
  const use = reach ? rowLine("place-reach", reach, summaryLine(reach), r.path, "p") : null;
  const sources = from.length ? el("ul", {}, from.map(d => el("li", {}, [d.r ? el("a", { href: href(d.r), text: d.name }) : rowLine("", d.name, d.name, r.path, "span")]))) : null;
  const standing = principleAttribution(r, compact && from.length);
  const evidence = compact && sources
    ? el("details", { class: "place-from", id: "principle-evidence-" + r.path }, [el("summary", {}, [standing]), sources, use])
    : el("div", { class: "place-from" }, [standing, sources]);
  return el("li", { class: "place-card reader-sheet", style: "--i:" + Math.min(i, 8) }, [
    el("h2", { class: "place-sentence" }, [el("a", { href: href(r), text: pageName(r) })]),
    reason ? rowLine("place-reason", reason, summaryLine(reason), r.path, "p") : null,
    evidence, compact && sources ? null : use]);
}

// A decision page (rem-abstract): the question as its name, a lead that says what was chosen, ## Why,
// ## What it cost, ## Sources.
const DECISION_WHY = /^(?:why|为什么|原因|理由)$/i, DECISION_COST = /^(?:what it cost|cost|costs|代价|成本)$/i, DECISION_SOURCES = /^(?:sources?|来源)$/i;
// The day the page itself says the choice was made ("Chosen 2026-09-02", "Decided: …"). Never the day the page
// was written or extracted: that is REM's date, and a reader takes a date on a decision as the decision's.
const DECIDED = new RegExp([
  String.raw`\b(?:chosen|chose|decided|settled|agreed|adopted|picked)\b(?:\s+(?:on|in))?\s+(\d{4}-\d{2}-\d{2})`,
  String.raw`(?:选定|决定|确定|敲定|定)于?\s*(\d{4}-\d{2}-\d{2})`,
  String.raw`(\d{4}-\d{2}-\d{2})\s*(?:选定|决定|确定|敲定)`,
  String.raw`^\s*(?:[-*]\s*)?(?:\*\*)?(?:Decided|决定日期)(?:\*\*)?\s*[:：]\s*(?:\*\*)?\s*(\d{4}-\d{2}-\d{2})`].join("|"), "im");
function decidedOn(r) {
  const m = DECIDED.exec(known(r).intro);
  return m ? m[1] || m[2] || m[3] || m[4] : "";
}
// A decision's project is the one its page links to; failing that, the project page that links to it.
function decisionProjects(items) {
  const cited = new Map();
  for (const p of inCategory("projects")) for (const { path } of pageLinks(p.text, p.path)) if (!cited.has(path)) cited.set(path, p);
  const own = r => pageLinks(r.text, r.path).map(l => byPath(l.path)).find(p => p?.category === "projects");
  return new Map(items.map(r => [r.path, own(r) || cited.get(r.path) || null]));
}
function decisionGroups(items) {
  const project = decisionProjects(items), groups = new Map();
  for (const r of items) {
    const p = project.get(r.path), key = p ? p.path : "";
    if (!groups.has(key)) groups.set(key, { project: p, rows: [] });
    groups.get(key).rows.push(r);
  }
  const dated = (a, b) => decidedOn(b).localeCompare(decidedOn(a)) || a.title.localeCompare(b.title);
  return [...groups.values()].map(g => ({ ...g, rows: g.rows.sort(dated) }))
    .sort((a, b) => Number(!a.project) - Number(!b.project) || b.rows.length - a.rows.length || pageName(a.project).localeCompare(pageName(b.project)));
}
function decisionList(items) {
  const groups = decisionGroups(items), drawn = principlesByDecision();
  // One group with no project is just the list: a lone "No project" heading would say nothing.
  if (groups.length === 1 && !groups[0].project) return el("div", { class: "place-rows reader-sheet" }, groups[0].rows.map(r => decisionRow(r, drawn)));
  return el("div", { class: "place-groups" }, groups.map(g => el("section", { class: "place-group" }, [
    el("h2", { class: "place-group-head" }, [
      g.project ? el("a", { href: href(g.project), text: pageName(g.project) }) : el("span", { text: t("No project") }),
      el("span", { class: "place-group-n", text: g.rows.length === 1 ? t("1 decision") : t("{n} decisions", { n: g.rows.length }) })]),
    el("div", { class: "place-rows reader-sheet" }, g.rows.map(r => decisionRow(r, drawn)))])));
}
function principlesByDecision() {
  const drawn = new Map();
  for (const p of inCategory("principles")) for (const d of principleDecisions(p)) if (d.r) drawn.set(d.r.path, [...(drawn.get(d.r.path) || []), p]);
  return drawn;
}
// A native disclosure: Enter and Space toggle it, and find-in-page opens the row that holds the match.
function decisionRow(r, drawn) {
  const why = pageSection(r, DECISION_WHY), lead = known(r).intro, decided = decidedOn(r);
  const line = why || lead, plain = statementLead(summaryLine(line));
  return el("details", { class: "place-decision", "data-path": r.path }, [
    el("summary", { class: "place-row reader-row" }, [
      el("span", { class: "place-name", text: pageName(r) }),
      plain ? rowLine("place-line", line, plain, r.path, "span") : null,
      decided ? el("time", { class: "place-when", datetime: decided, text: t("Decided {date}", { date: calendarDate(decided) }) }) : null,
      icon("right", "place-turn")]),
    decisionOpen(r, lead, why, drawn.get(r.path) || [])]);
}
function decisionOpen(r, lead, why, principles) {
  const cost = pageSection(r, DECISION_COST), sources = decisionSources(r);
  const part = (name, node) => node ? [el("dt", { text: t(name) }), el("dd", {}, [node])] : [];
  const prose = text => text ? el("div", { class: "place-prose reader-prose", html: markdown(text, r.path) }) : null;
  return el("div", { class: "place-open reader-inset" }, [
    el("dl", {}, [
      ...part("Chosen", prose(lead)), ...part("Why", why.trim() === lead.trim() ? null : prose(why)), ...part("What it cost", prose(cost)),
      ...part("Principle", principles.length ? el("ul", { class: "place-links" }, principles.map(p => el("li", {}, [el("a", { href: href(p), text: pageName(p) })]))) : null),
      ...part("Source", sources.length ? el("ul", { class: "place-links" }, sources) : null)]),
    el("a", { class: "place-full", href: href(r), text: t("Open the full page →") })]);
}
// A source in words: whose words, the day they were said, the page they came from. Never the source's ID.
function decisionSources(r) {
  const seen = new Set(), rows = [];
  for (const line of pageSection(r, DECISION_SOURCES).split("\n").filter(l => /^\s*[-*]\s/.test(l))) {
    const day = (/\b\d{4}-\d{2}-\d{2}\b/.exec(line) || [])[0], from = byPath((/(?:originating page|来源页面?)[:：]\s*`?([\w./-]+\.md)/i.exec(line) || [])[1] || "");
    const words = [/[—–-]\s*(?:the\s+)?(?:owner|user)\b|所有者|用户/i.test(line) ? t("Your words") : "", day ? calendarDate(day) : ""].filter(Boolean).join(" · ");
    const key = words + "\0" + (from?.path || "");
    if ((!words && !from) || seen.has(key)) continue;
    seen.add(key);
    rows.push(el("li", {}, [words, words && from ? " · " : "", from ? el("a", { href: href(from), text: pageName(from) }) : null]));
  }
  return rows.slice(0, 3);
}

// Opportunities, Works and Devices: the same row as a decision's, as a link. The date is the page's own last
// activity (census.py) or the day its facts state, in words; a page that states none shows none, never the file's.
const STATED_DAY = /^\s*(?:[-*]\s*)?(?:\*\*)?(?:Last activity|Last seen|Date|Made|最近活动|日期)(?:\*\*)?\s*[:：]\s*(\d{4}-\d{2}-\d{2})/im;
function statedDay(r) { return r.last_activity || (STATED_DAY.exec(r.text || "") || [])[1] || ""; }
function placeList(items) {
  return el("ul", { class: "place-rows reader-sheet" }, items.slice().sort((a, b) => statedDay(b).localeCompare(statedDay(a)) || pageName(a).localeCompare(pageName(b))).map(r => {
    const raw = known(r).summary, plain = summaryLine(raw), last = statedDay(r);
    return el("li", {}, [el("a", { class: "place-row reader-row", href: href(r) }, [
      el("span", { class: "place-name", text: pageName(r) }),
      plain ? rowLine("place-line", raw, plain.length > 200 ? plain.slice(0, 197) + "…" : plain, r.path, "span") : null,
      last ? el("time", { class: "place-when", datetime: last.slice(0, 10), text: shortDate(last) }) : null])]);
  }));
}

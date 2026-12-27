// A decision, knowledge entry or principle is titled by what it says, so its title follows the reader's language
// wherever it is shown: list, head, search, graph (#3142, owner 2026-11-19: «decision 的标题为什么是英文的呢？»).
// People, organisations and projects are titled by names, which stay as written. Links go by path, never title.
const STATEMENT_CATEGORIES = ["decisions", "knowledge", "principles"];
function localiseTitles() {
  for (const r of REM.records || []) {
    if (!STATEMENT_CATEGORIES.includes(r.category)) continue;
    r.title_original ??= r.title;
    const translated = uiLanguage !== "en" ? (r.translations?.[uiLanguage] || "") : "";
    const head = /^# (.+)$/m.exec(translated);
    const title = head ? head[1].trim() : r.title_original;
    // A privacy label is never printed in a title (#3159): the page keeps it; the list hides the title in private
    // mode like any labelled passage.
    r.private = r.private || hasPrivacy(title);
    r.title = title.replace(/\s*[\[［]#?(?:personal|sensitive|private)[\]］]/gi, "").trim();
  }
}
// Route-owned page width. A missing record still gets a reading frame, and
// choosing a skin does not change which view a link opens.
function readerPageLayout(state, closed) {
  if (closed) return "reading";
  if (state.reviews || state.query) return "directory";
  if (state.record === "skills/catalog/index.md") return "directory";
  if (state.record) return state.record.startsWith("sessions/") ? "workspace" : "reading";
  if (state.view === "changes" || state.view === "activity") return "directory";
  if (state.view === "open" || state.view === "agenda" || knowledgeShowsGraph(state)) return "workspace";
  if (!state.category || ["agenda", "projects"].includes(state.category)) return "workspace";
  return "directory";
}
function render() {
  if (!REM) return;
  const state = route();
  const main = document.getElementById("main");
  const header = document.querySelector(".top");
  header.classList.toggle("memory-find", state.view === "memory" || !!state.query);
  header.classList.toggle("work-view", ["open", "bots"].includes(railPlace(railActive())));
  document.getElementById("record-list")?.remove();
  if (revealedPage !== state.record) revealedPage = "";
  const closed = publicClosedPlace(state);
  main.dataset.layout = readerPageLayout(state, closed);
  main.toggleAttribute("data-wide-directory", !state.record && !state.query && !state.reviews &&
    ["people", "orgs", "skills", "keys", "principles", "knowledge"].includes(state.category));
  if (state.view !== "open" || state.item) document.querySelector(".bau-toast")?.remove();
  localiseTitles();
  listedRecords._c = null;
  renderLangProgress();
  threadEntries.cacheEnabled = true;
  // An opened page with no Chinese version is asked for at once (live reader); its state is the top bar's (#3143).
  if (state.record && byPath(state.record)) translationQueued(byPath(state.record));
  if (!detailReady && needsDetails(state)) {
    main.classList.remove("reading", "wide");
    renderRail(railActive());
    main.replaceChildren(el("p", { role: "status", text: t("Loading…") }));
    loadDetails().then(render, error => {
      detailLoad = null;
      if (!needsDetails(route())) return;
      const retry = el("button", { type: "button", text: t("Try again") });
      retry.onclick = render;
      main.replaceChildren(el("p", { role: "alert", text: error.message }), retry);
    });
    return;
  }
  const opening = state.record && byPath(state.record);
  if (pageBodyMissing(opening)) {
    main.classList.remove("reading", "wide");
    renderRail(railActive());
    main.replaceChildren(el("p", { role: "status", text: t("Opening this page…") }));
    loadPageBody(opening).then(render, error => {
      if (route().record !== opening.path) return;
      const retry = el("button", { type: "button", text: t("Try again") });
      retry.onclick = render;
      main.replaceChildren(el("p", { role: "alert", text: error.message }), retry);
    });
    return;
  }
  if (railActive() !== "today") todayCal.expanded = false;
  const curHash = location.hash;
  beginListRender(curHash, state);
  cacheChineseInterface();
  for (const r of REM.records) swapLanguage(r, r.readLanguage ?? (uiLanguage === "en" ? "" : uiLanguage));
  // A session whose title came from a labelled turn is named in the reader's own words, in its current language.
  for (const r of REM.records) if (r.session_title_hidden) Object.defineProperty(r, "title", { get: () => t("This session's content is hidden"), configurable: true });
  memoryPass = lastPass();
  document.documentElement.lang = uiLanguage;
  document.getElementById("nav").setAttribute("aria-label", t("Categories"));
  document.getElementById("q").placeholder = t("Search");
  document.getElementById("q").setAttribute("aria-label", t("Search the notebook"));
  document.querySelector(".skip").textContent = t("Skip to content");
  document.querySelector(".search .kbd").setAttribute("aria-label", t("Command palette"));
  const { record: r, category: c, query, related, heading, view, reviews } = state;
  renderRail(railActive());
  renderCrumb(state);
  const box = document.getElementById("q");
  if (!(document.activeElement === box && box.value.trim() === (query || "")) && box.value !== (query || "")) box.value = query || "";
  document.getElementById("main").classList.toggle("wide", !!(c && !r && !query && !reviews && ((COLUMNS[c] || c === "people" || c === "skills") && inCategory(c).length)));
  const reading = r && byPath(r);
  document.getElementById("main").classList.toggle("reading", !query && !reviews && !!reading && ["people", "orgs", "projects", "skills", "agents", "devices", "keys", "notes", "agenda", ...ENTRY_KINDS].includes(reading.category) && reading.path !== "skills/catalog/index.md");
  if (closed) main.replaceChildren(publicGate(closed, !!r));
  else if (reviews) reviewPage();
  else if (query) search(query, related);
  else if (r) record(r, heading);
  else if (view === "skin-guide") renderSkinGuide(main);
  else if (view === "connections") connectionsPage(main);
  else if (view === "memory") memoryHub();
  else if (view === "bots") botsHub();
  else if (view === "open" || view === "changes") taskView(view);
  else if (view === "activity" || c === "logs" || c === "notes") activityView();
  else if (knowledgeShowsGraph({ category: c, view })) knowledgeGraph();
  else if (c === "agenda" || view === "agenda") { todayCal.expanded = true; overview(); document.getElementById("today-calendar")?.scrollIntoView({ block: "start" }); }
  else if (c) { category(c); tagBarInto(c); }
  else { overview(); if (curHash === "#today-calendar") document.getElementById("today-calendar")?.scrollIntoView({ block: "start" }); }
  if (!closed && !query && !reviews && reading) recordList(reading, main);
  quietLaterPrimaries(document.getElementById("main"));
  tidyText(document.getElementById("main"));
  document.title = (reviews ? t("Questions & connections") : closed && r ? label(closed) : r ? (pageCovered(byPath(r)) || privateTopicHidden(byPath(r) || {}) ? t("Hidden labelled passage") : byPath(r)?.title || t("Missing page")) : query ? t("Search: ") + query :
    view === "connections" ? t("Connections") : view === "skin-guide" ? t("Skin design guide") : view === "memory" ? t("Memory") : view === "bots" ? "Bot" : view === "open" ? t("To-do") : view === "changes" ? t("Memory changes") : view === "activity" ? t("Activity") : view === "graph" || c === "all" ? label("knowledge") : c ? label(c) : t("Today")) + " · co rem";
  for (const link of document.querySelectorAll("#nav a.active")) link.setAttribute("aria-current", "page");
  const viewKey = r || c || view || (reviews ? "reviews" : query ? "search" : "today");
  if (viewKey !== entranceView) document.querySelectorAll("#main .fresh-label, #main .updated-label, #main .changed-value").forEach(node => node.classList.add("memory-enter"));
  entranceView = viewKey;
  refreshFocusExpansion();
  finishListRender();
  restoreAfterReload();
}

// Where you are, in the top bar: the day on Today, the list a record belongs to, or the page's name.
function recordList(current, main) {
  if (!["people","orgs","projects","principles","decisions","knowledge"].includes(current.category)) return;
  const rows = inCategory(current.category);
  if (rows.length < 2) return;
  // Bound directory work for large notebooks. The heading always opens the full list.
  const offset = Math.max(0,rows.findIndex(r => r.path === current.path) - 10);
  const links = rows.slice(offset,offset + 24).map(r => el("a", {
    href:href(r), text: privateTopicHidden(r) ? t("Hidden labelled passage") : pageName(r),
    "aria-current":r.path === current.path ? "page" : null
  }));
  const category = label(current.category);
  main.before(el("nav",{id:"record-list","aria-label":category}, [
    el("a",{href:categoryHref(current.category),text:category}), ...links]));
}

function renderCrumb({ record: r, category: c, query, view, reviews }) {
  const page = r && byPath(r);
  const rCat = !page && r ? r.split("/")[0] : "";
  const name = query ? t("Search") : reviews ? t("Questions & connections") : view === "connections" ? t("Connections") : view === "skin-guide" ? t("Skin design guide") : view === "memory" ? t("Memory") : view === "bots" ? "Bot" : view === "open" ? t("To-do") : view === "changes" ? t("Memory changes")
    : view === "activity" || c === "logs" || c === "notes" ? t("Activity") : view === "agenda" ? label("agenda") : view === "graph" || c === "all" ? label("knowledge") : c ? label(c) : rCat && CATEGORY_LABEL[rCat] ? label(rCat) : todayCrumb();
  const crumb = document.getElementById("crumb");
  if (!page && (c || view === "graph" || view === "activity" || view === "changes" || view === "agenda")) {
    const agenda = view === "agenda" || c === "agenda";
    crumb.replaceChildren(el("a",{href:agenda ? "#view=open" : "#view=memory", text:"‹ " + (agenda ? t("To-do") : t("Memory"))}));
    return;
  }
  crumb.replaceChildren(page ? el("a", { "data-list-back": "‹ ", href: categoryHref(page.category), text: "‹ " + (page.category === "notes" ? label("notes") : categoryName(page.category)) }) : name);
}
function sourceFind(excerpt, quote) {
  const input = el("input", { type: "search", id: "evidence-find-input", "aria-label": t("Find in archived source") });
  const next = el("button", { type: "button", text: t("Next match"), disabled: "" });
  const status = el("span", { class: "evidence-find-status", role: "status" });
  const original = quote.innerHTML;
  let matches = [], current = 0, term = "";
  function show() {
    const at = matches[current];
    const mark = el("mark", { text: excerpt.slice(at, at + term.length) });
    quote.replaceChildren(document.createTextNode(excerpt.slice(0, at)), mark,
      document.createTextNode(excerpt.slice(at + term.length)));
    status.textContent = t("Match {n} of {m} in the archived excerpt", { n: current + 1, m: matches.length });
    scrollEvidenceSpan(quote.closest(".evidence-panel"), mark);
  }
  input.oninput = () => {
    term = input.value.trim();
    matches = [];
    quote.textContent = excerpt;
    next.disabled = true;
    if (!term) { quote.innerHTML = original; status.textContent = ""; evidenceLayout(); return; }
    const escaped = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    matches = [...excerpt.matchAll(new RegExp(escaped, "gi"))].map(match => match.index);
    if (!matches.length) { status.textContent = t("No match in the archived excerpt"); evidenceLayout(); return; }
    current = 0;
    next.disabled = matches.length < 2;
    show();
  };
  next.onclick = () => { current = (current + 1) % matches.length; show(); };
  input.onkeydown = event => { if (event.key === "Enter") { event.preventDefault(); if (!next.disabled) next.click(); } };
  return el("div", { class: "evidence-find" }, [
    el("label", { for: "evidence-find-input", text: t("Find a word or phrase in this source") }),
    el("div", { class: "evidence-find-controls" }, [input, next]), status]);
}

// A mail as a message (#2106): who wrote it, to whom, when, then the words.
function mailbox(text) {
  const m = /^\s*"?([^"<]*?)"?\s*<([^>]+)>\s*$/.exec(text || "");
  const address = (m ? m[2] : text || "").trim().toLowerCase();
  return { name: (m && m[1].trim()) || (!address.includes("@") ? (text || "").trim() : address.split("@")[0]), address };
}
let PEOPLE_BY_ADDRESS = null;
function personByAddress(address) {
  if (!PEOPLE_BY_ADDRESS) {
    PEOPLE_BY_ADDRESS = new Map();
    for (const r of REM.records.filter(r => r.category === "people"))
      for (const field of ["Email", "Handles"])
        for (const i of parseFacts(r).get(field) || [])
          for (const address of i.value.toLowerCase().match(/[\w.+-]+@[\w-]+\.[\w.-]+/g) || [])
            if (!PEOPLE_BY_ADDRESS.has(address) || r.path === REM.owner) PEOPLE_BY_ADDRESS.set(address, r);
  }
  return PEOPLE_BY_ADDRESS.get(address);
}
function avatar(name) {
  const words = name.replace(/[^\p{L}\p{N} ]/gu, " ").trim().split(/\s+/);
  const initials = (words.length > 1 ? words[0][0] + words.at(-1)[0] : (words[0] || "?").slice(0, 2)).toUpperCase();
  return el("span", { class: "msg-avatar", "aria-hidden": "true", text: initials });
}
function personChip(text) {
  const who = mailbox(text), page = personByAddress(who.address);
  const name = page && page.path === REM.owner ? t("you") : page ? page.title : who.name;
  return el(page ? "a" : "span", { class: "msg-person", title: who.address, ...(page ? { href: href(page) } : {}) },
    [avatar(name), el("span", { text: name })]);
}
function messageMeta(context) {
  const sent = context.time ? fmtTime(context.time) : t("Sent date unknown");
  return [sent, sourceChannel(context.source)].filter(Boolean).join(" · ");
}
function mailMessage(context, quote) {
  const subject = context.subject || REM.conversations?.[context.thread]?.subject;
  const headers = context.participants || {};
  const list = value => (Array.isArray(value) ? value : value ? String(value).split(/,\s*(?=[^,]*@)/) : []).filter(Boolean);
  const from = list(headers.from)[0] || context.sender || "";
  const rows = [["To", list(headers.to)], ["Cc", list(headers.cc)]].filter(([, people]) => people.length);
  return el("article", { class: "msg" }, [
    el("div", { class: "msg-envelope" }, [el("header", { class: "msg-head" }, [el("span", { class: "msg-from" }, [personChip(from),
        el("span", { class: "msg-address", text: mailbox(from).address })]),
      el("time", { class: "msg-time", text: messageMeta(context), title: context.time ? t("Sent at {time}", { time: fmtTime(context.time) }) : t("Sent date unknown") })]),
    ...(subject ? [el("p", { class: "msg-subject evidence-subject", text: subject })] : [])]),
    ...(rows.length ? [el("div", { class: "msg-people evidence-participants" }, rows.map(([label, people]) =>
      el("div", { class: "msg-row" }, [el("span", { class: "msg-label", text: t(label) }), ...people.map(personChip)])))] : []),
    context.body_empty ? el("p", { class: "evidence-empty-body reader-empty", text: t(context.header_only ? "REM kept who wrote this and when, not the message itself."
      : "The retained message has no body text. Its headers are available.") })
      : el("div", { class: "msg-body" }, [quote])]);
}
// Match original words only; offsets keep whitespace and punctuation intact.
function spanMatch(text, phrase, wholeWords = false) {
  if (phrase.trim().length > 60000) return null;
  const pattern = phrase.trim().split(/\s+/).map(word => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\s+");
  const bounded = wholeWords ? "(?<![\\p{L}\\p{N}])" + pattern + "(?![\\p{L}\\p{N}])" : pattern;
  const match = new RegExp(bounded, "iu").exec(text.slice(0, 60000));
  return match ? [match.index, match.index + match[0].length] : null;
}
function supportingSpan(claim, excerpt) {
  const quotes = [...claim.matchAll(/“([^”]{6,})”|"([^"\n]{6,})"/g)];
  for (const quote of quotes) {
    const phrase = quote[1] || quote[2];
    if (phrase.trim().replace(/\s+/g, " ").length < 6) continue;
    const source = spanMatch(excerpt, phrase);
    if (source) return { claim: [quote.index + 1, quote.index + 1 + phrase.length], source };
  }
  if (quotes.length) return null;
  const words = [...claim.matchAll(/[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)*/gu)].slice(0, 80);
  for (let length = words.length; length >= 4; length--)
    for (let start = 0; start + length <= words.length; start++) {
      const begin = words[start].index, end = words[start + length - 1].index + words[start + length - 1][0].length;
      const source = spanMatch(excerpt, claim.slice(begin, end), true);
      if (source)
        return { claim: [begin, end], source };
    }
  return null;
}
function markedSpan(text, range) {
  return range ? esc(text.slice(0, range[0])) + '<mark class="span">' + esc(text.slice(...range)) + '</mark>' + esc(text.slice(range[1])) : esc(text);
}
function evidenceText(range) {
  return evidenceWords(range.cloneContents());
}
// The words a quote shows: no chips, labels or a copy button's hidden "Copied" (rc35 hunt: a profile-card row
// quoted as "mara@…Copiedworkmara@…Copiedpersonal"), and each value and its qualifier apart.
function evidenceWords(copy) {
  copy.querySelectorAll(".cite, .badge.reader-tag, .privacy-tag, .dir, .age, .when, .pc-done, .pc-cites").forEach(node => node.remove());
  copy.querySelectorAll(".pc-item + .pc-item").forEach(node => node.before(" · "));
  copy.querySelectorAll(".pc-after, .qual").forEach(node => node.before(" "));
  return copy.textContent.replace(/\u2060/g, "").replace(/[ \t]+/g, " ").trim();
}
function sentenceEnds(text) {
  const ends = [0];
  // Quotes and parentheticals are units, including a quote's closing full stop.
  for (const match of text.matchAll(/“[^”]*”|「[^」]*」|"[^"\n]*"|\([^)]*\)|（[^）]*）|[.!?;](?=\s)|[。！？；]/g)) {
    if (match[0].length !== 1) continue;
    if (match[0] === "." && /\b(?:[a-z]\.){2,}$|\b(?:Dr|Mr|Mrs|Ms|Prof|Sr|Jr|St|vs|etc)\.$/i.test(text.slice(0, match.index + 1))) continue;
    ends.push(match.index + 1);
  }
  return ends;
}
function evidenceSentence(trigger, line) {
  const content = line.querySelector(".focus-statement") || line;
  const range = document.createRange();
  range.selectNodeContents(content);
  if (content.contains(trigger)) {
    const chips = [...content.querySelectorAll("a.cite")];
    let first = chips.indexOf(trigger);
    if (first < 0) return "";
    // Every adjacent chip supports the words before the group's first chip.
    for (; first > 0; first--) {
      range.setStartAfter(chips[first - 1]);
      range.setEndBefore(chips[first]);
      if (range.toString().trim()) break;
    }
    range.selectNodeContents(content);
    range.setEndBefore(chips[first]);
    if (first > 0) range.setStartAfter(chips[first - 1]);
  }
  const before = evidenceText(range), start = sentenceEnds(before).at(-1);
  const sentence = before.slice(start).trim();
  if (sentence.length >= 20) return sentence;
  // A short prefix may have its remaining words after the chip.
  range.setEnd(content, content.childNodes.length);
  const text = evidenceText(range), end = sentenceEnds(text).find(at => at >= before.length && at > start);
  return text.slice(start, end).trim();
}
function evidenceLine(trigger) {
  if (trigger === document.body) return { text: "", numbers: [] };
  const line = trigger.closest("li, p, dd, blockquote, .ov-say") || trigger.closest(".focus-head") || trigger.parentElement;
  const copy = (line.querySelector(".focus-statement") || line).cloneNode(true);
  const path = new URLSearchParams((trigger?.hash || location.hash || "").slice(1)).get("r");
  const chips = [...line.querySelectorAll("a.cite")].filter(chip => new URLSearchParams(chip.hash.slice(1)).get("r") === path);
  const numbers = chips.flatMap(chip => (chip.dataset.sources || new URLSearchParams(chip.hash.slice(1)).get("h")?.replace("src-", "") || "").split(" "));
  const sentence = evidenceSentence(trigger, line);
  return { text: sentence || evidenceWords(copy), numbers: [...new Set(numbers.filter(Boolean))] };
}
function scrollEvidenceSpan(panel, mark = panel.querySelector(".evidence-original mark.span")) {
  const headerHeight = evidenceLayout(mark?.closest(".evidence-original"));
  if (!mark || !mark.getClientRects().length) return;
  const bounds = mark.getBoundingClientRect(), claim = panel.querySelector(".evidence-claim");
  const origin = panel.getBoundingClientRect().top + panel.clientTop - panel.scrollTop;
  const markTop = bounds.top - origin;
  // Keep the claim below the header unless the source would stay off-screen.
  let preferred = 0;
  if (claim) {
    const claimTop = claim.getBoundingClientRect().top - origin;
    preferred = Math.min(markTop - claimTop - claim.offsetHeight - 16, claimTop - headerHeight - 16);
  }
  const reveal = Math.min(markTop - headerHeight - 16, bounds.bottom - origin - panel.clientHeight + 16);
  panel.scrollTo({ top: Math.max(0, preferred, reveal),
    behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
}
let evidenceTrigger = null;
function evidenceLayout(active) {
  const panel = document.getElementById("evidence-panel"), narrow = innerWidth < 1100;
  document.querySelector(".app").inert = !!panel && !panel.parentElement.hidden && narrow;
  panel?.setAttribute("aria-modal", String(narrow));
  if (!panel) return 0;
  const top = panel.querySelector(".evidence-top").offsetHeight;
  panel.style.setProperty("--evidence-top-height", top + "px");
  // A thread can contain several search fields and envelopes of different heights.
  let headerHeight = top;
  for (const card of panel.querySelectorAll(".evidence-original")) {
    const find = card.querySelector(".evidence-find")?.offsetHeight || 0;
    const envelope = card.querySelector(".msg-envelope");
    const height = envelope?.offsetHeight || 0;
    // Only pin mail when the controls together fit the reader's mobile header budget.
    const pin = top + find + height <= panel.clientHeight * 0.36;
    card.style.setProperty("--evidence-find-height", find + "px");
    envelope?.classList.toggle("unpinned", !pin);
    if (card === active) headerHeight += find + (pin ? height : 0);
  }
  return headerHeight;
}
function closeEvidence() {
  const layer = document.getElementById("evidence-layer");
  if (!layer || layer.hidden) return;
  layer.hidden = true;
  const openPanel = document.getElementById("evidence-panel");
  openPanel?.cancelSourceRead?.();
  openPanel?.querySelector(".revealed-source")?.remove();
  if (openPanel) openPanel.onscroll = null;
  document.querySelectorAll(".tl-e.on").forEach(row => row.classList.remove("on"));
  document.body.classList.remove("evidence-open");
  evidenceLayout();
  const href = evidenceTrigger?.getAttribute("href");
  const trigger = evidenceTrigger?.isConnected ? evidenceTrigger
    : (href ? document.querySelector(`a.cite[href="${CSS.escape(href)}"]`) : null);
  trigger?.focus({ preventScroll: true });
  // The desktop side panel reflows the note. Return to the line the reader tapped.
  const origin = openPanel?.wechatOrigin;
  if (origin && origin.trigger === trigger && trigger.isConnected && trigger.getClientRects().length) {
    window.scrollBy({ top: trigger.getBoundingClientRect().top - origin.top, behavior: "instant" });
  }
  if (openPanel) openPanel.wechatOrigin = null;
}
function evidencePanel() {
  let panel = document.getElementById("evidence-panel");
  if (panel) return panel;
  const backdrop = el("div", { class: "evidence-backdrop", "aria-hidden": "true" });
  backdrop.onclick = closeEvidence;
  panel = el("aside", { id: "evidence-panel", class: "evidence-panel", role: "dialog", "aria-label": t("Source context"), tabindex: "-1" });
  document.body.appendChild(el("div", { id: "evidence-layer", class: "evidence-layer", hidden: "" }, [backdrop, panel]));
  return panel;
}
function attachmentPreview(context) {
  const url = context.url || context.file || "", name = context.filename || t("the file");
  if (!/^https?:$/.test(location.protocol) || !url.startsWith("/rem/attachment?")) return null;
  if (context.preview_kind === "pdf" || /\.pdf$/i.test(name)) {
    return el("iframe", { class: "evidence-pdf-frame", src: url, title: name });
  }
  if (context.preview_kind === "image" || /\.(png|jpe?g|gif|webp)$/i.test(name)) {
    return el("img", { class: "evidence-image-preview", src: url, alt: name });
  }
  return null;
}
// The local Host returns only retained originals. Snapshots use the citations already
// available to the reader, and never stitch together legacy quotes by sender.
function wechatTimeline(record, context, anchor, quote) {
  const verified = /^wechat:[a-f0-9]{64}$/.test(context.thread);
  const cached = new Map([[anchor, context]]);
  for (const item of verified ? sourceList(record) : []) {
    const id = sourceId(item.text, item.plain), other = REM.source_context?.[id];
    if (other?.source === "wechat" && other.thread === context.thread) cached.set(id, other);
  }
  // A private offline file already carries the owner's other visible citations.
  if (verified && !REM.live && REM.shared === false) {
    for (const [id, other] of Object.entries(REM.source_context || {})) {
      if (other?.source === "wechat" && other.thread === context.thread) cached.set(id, other);
    }
  }
  const zh = uiLanguage === "zh";
  const timeline = el("section", { class: "wechat-history private", role: "region",
    "aria-label": zh ? "微信原消息" : "Retained WeChat messages" });
  function bubble(id, message) {
    const mine = message.direction === "outgoing", current = id === anchor;
    const name = sourceSender(message) || (zh ? "微信" : "WeChat");
    const body = current && message.excerpt === context.excerpt && !context.truncated ? quote
      : el("blockquote", { text: message.excerpt + (message.truncated ? "…" : "") });
    const row = el("article", { class: "source-chat" + (mine ? " outgoing" : ""), "data-message": id }, [
      el("span", { class: "wechat-avatar", "aria-hidden": "true", text: Array.from(name)[0] }),
      el("div", { class: "wechat-content" }, [
        el("div", { class: "evidence-meta", text: [current && (zh ? "当前引用" : "Cited here"),
          name, message.time && fmtTime(message.time)].filter(Boolean).join(" · ") }), body])]);
    if (current) row.setAttribute("aria-current", "true");
    return row;
  }
  const initial = [...cached].sort((a,b) => Date.parse(a[1].time) - Date.parse(b[1].time) || a[0].localeCompare(b[0]));
  timeline.append(...initial.map(([id, m]) => bubble(id, m)));
  const panel = evidencePanel();
  const visible = () => timeline.isConnected && timeline.getClientRects().length && !panel.parentElement.hidden;
  function center() {
    const selected = timeline.querySelector("[aria-current]");
    if (!visible() || !selected) return;
    const top = selected.getBoundingClientRect().top - panel.getBoundingClientRect().top;
    panel.scrollTop += top - Math.max(76, (panel.clientHeight - selected.offsetHeight) / 2);
  }
  let started = false, pending = false, before = false, after = false;
  function load(side = "") {
    if (!visible() || pending || !verified || !liveHere() || !/^https?:$/.test(location.protocol)) return;
    pending = true;
    const query = new URLSearchParams({ id: anchor, view: "wechat" });
    const initialScroll = panel.scrollTop;
    const first = timeline.firstElementChild;
    if (side) {
      query.set("side", side);
      query.set("cursor", (side === "before" ? first : timeline.lastElementChild).dataset.message);
    }
    // Keep the saved bubbles and use the existing sticky heading while reconnecting.
    const status = panel.querySelector(".evidence-top span"), heading = status.textContent;
    status.setAttribute("role", "status");
    readRetained(status, query, (reply, page) => {
      if (!reply.ok || !Array.isArray(page?.messages) || !page.messages.length ||
          page.messages.some(m => m?.thread !== context.thread || typeof m.excerpt !== "string") ||
          (!side && !page.messages.some(m => m.id === anchor))) {
        panel.onscroll = null;
        status.textContent = t([401, 403].includes(reply.status)
          ? "Access to more messages is restricted." : "More messages are unavailable.");
        return;
      }
      pending = false;
      status.textContent = heading;
      const rows = page.messages.map(m => bubble(m.id, m));
      if (side !== "after") before = page.before;
      if (side !== "before") after = page.after;
      if (side === "before") {
        const offset = first.getBoundingClientRect().top;
        timeline.prepend(...rows);
        panel.scrollTop += first.getBoundingClientRect().top - offset;
      } else if (side) timeline.append(...rows);
      else {
        const reading = Math.abs(panel.scrollTop - initialScroll) > 8 &&
          [...timeline.children].find(row => row.getBoundingClientRect().bottom > panel.getBoundingClientRect().top + 56);
        const same = reading && rows.find(row => row.dataset.message === reading.dataset.message);
        const offset = same && reading.getBoundingClientRect().top;
        timeline.replaceChildren(...rows);
        if (same) panel.scrollTop += same.getBoundingClientRect().top - offset;
        else center();
      }
      // A fast swipe can reach the opposite edge while this page is retrying.
      if (side) checkEdge();
    }, visible);
  }
  function checkEdge() {
    if (before && panel.scrollTop < 140) load("before");
    else if (after && panel.scrollHeight - panel.clientHeight - panel.scrollTop < 140) load("after");
  }
  timeline.activate = () => {
    center();
    if (!visible() || started) return;
    started = true;
    panel.onscroll = checkEdge;
    load();
  };
  return timeline;
}

// Only neighbouring citations already authorised for this page. Subject or sender alone
// cannot identify a conversation, especially in old notebooks with no chat identifier.
function citedMessages(record, context, quote, anchor) {
  if (context.source === "wechat") return wechatTimeline(record, context, anchor, quote);
  const mail = ["gmail", "outlook"].includes(context.source);
  if (!mail) return evidenceOriginal(context, quote);
  const verified = context.thread?.startsWith("mail:" + context.source + ":");
  const messages = new Set([context]);
  if (verified && Number.isFinite(Date.parse(context.time))) {
    for (const item of sourceList(record)) {
      const other = REM.source_context?.[sourceId(item.text, item.plain)];
      if (other?.source === context.source && other.thread === context.thread &&
          Number.isFinite(Date.parse(other.time))) messages.add(other);
    }
  }
  const ordered = [...messages].sort((a, b) => Date.parse(a.time) - Date.parse(b.time));
  const index = ordered.indexOf(context);
  const rows = ordered.slice(Math.max(0, index - 2), index + 3).map(message => {
    const current = message === context;
    const body = current ? quote : el("blockquote", { text: (message.excerpt || "") + (message.truncated ? "…" : "") });
    const card = evidenceOriginal(message, body);
    if (current) card.setAttribute("aria-current", "true");
    if (!current) {
      const neighbour = el("details", { class: "private source-neighbour" }, [
        el("summary", { text: [sourceSender(message), fmtTime(message.time)].filter(Boolean).join(" · ") }), card]);
      neighbour.ontoggle = () => evidenceLayout();
      return neighbour;
    }
    return card;
  });
  if (rows.length === 1) return rows[0];
  const label = sourceChannel(context.source) + " · " + (uiLanguage === "zh" ? "本页引用的消息" : "Messages cited on this page");
  return el("section", { class: "source-thread private" }, [el("p", { class: "evidence-meta", text: label }), ...rows]);
}

function evidenceOriginal(context, quote) {
  const mail = /^(gmail|outlook)$/.test(context.source), attachment = context.source === "attachment";
  const structured = attachment && (/\.(xlsx|csv|docx|pptx)$/i.test(context.filename || "")
    || /Sheet:| \| /.test(context.excerpt || ""));
  const original = structured ? el("pre", { class: "evidence-structured", html: quote.innerHTML }) : quote;
  const revision = /:([0-9a-f]{40,64}):(.+)$/.exec(context.origin || "");
  const origin = revision ? revision[2] + " @ " + revision[1].slice(0, 8) : context.origin?.split("/").at(-1) || "";
  return el("div", { class: "evidence-original private" }, [
    ...(!mail ? [el("p", { class: "evidence-meta", text: /^skill-(source|reference)$/.test(context.source) ? t("Instruction excerpt") : [sourceChannel(context.source), sourceSender(context), context.time && fmtTime(context.time)].filter(Boolean).join(" · ") })] : []),
    ...(context.excerpt?.length > 2000 ? [sourceFind(original.textContent, original)] : []),
    ...(attachment ? [attachmentPreview(context)] : []),
    ...(mail ? [mailMessage(context, quote)] : attachment && !context.excerpt ? [] : [original]),
    ...(origin ? [el("p", { class: "evidence-meta", text: origin })] : []),
    ...(revision ? [el("details", { class: "evidence-source-id" }, [el("summary", { text: t("Full source ID") }), el("code", { text: context.origin })])] : []),
    el("p", { class: "evidence-meta", text: [context.captured_at ? t(mail ? "Retrieved" : "Captured") + " " + fmtTime(context.captured_at) : "",
      context.retained_at && !context.captured_at ? t("Archived") + " " + fmtTime(context.retained_at) : "", context.body_format].filter(Boolean).join(" · ") }),
    ...(context.url || context.file ? [el("a", { class: "evidence-open-file", href: context.url || context.file, target: "_blank", rel: "noopener", text: `${t("Open")} ${context.filename || t("the file")} →` })] : []),
    ...(context.mapped_session_folder ? [el("p", { class: "evidence-meta", text: t("Mapped project session folder") + ": " + context.mapped_session_folder + " · " + t("Source routing only; does not verify completion") })] : []),
    ...(context.input_scope ? [el("p", { class: "evidence-input-scope", text: inputScopeText(context.input_scope) })] : []),
    ...(context.truncated ? [el("p", { class: "evidence-meta", text: t("This archived excerpt is truncated; find searches only the text shown.") })] : [])]);
}
function sourceIdentity(context) {
  const from = context.participants?.from;
  const sender = (Array.isArray(from) ? from[0] : from) || context.sender || "";
  return byPath(sender)?.title || sourceSender(context);
}
function openEvidence(r, number, trigger, { fromList = false, missing = false, refresh = false } = {}) {
  const source = sourceList(r).find(item => item.n.toLowerCase() === number.toLowerCase()) || { n: number.toUpperCase(), text: "" };
  // From the Sources list there is no line of the page to quote: the card is the source alone (#3134).
  const sourceKey = sourceId(source.text, source.plain);
  const saved = REM.source_context?.[sourceKey];
  const chat = sourceKey?.startsWith("wechat:") || saved?.source === "wechat";
  const hiddenChat = chat && privacyLevel === "public";
  const context = hiddenChat ? null : saved;
  const line = fromList ? { text: "", numbers: [] } : evidenceLine(trigger);
  const numbers = line.numbers.length ? line.numbers : [source.n];
  const excerpt = context?.excerpt || "", span = supportingSpan(line.text, excerpt);
  const panel = evidencePanel();
  const heading = chat ? (context ? (uiLanguage === "zh" ? "微信 · 已保存的消息" : "WeChat · Saved messages") : t("WeChat"))
    : fromList ? t("Source {n}", { n: source.n })
    : t("Source {n} of {m} for this line", { n: numbers.indexOf(source.n) + 1, m: numbers.length });
  // Preserve both the hit target and the original scroll anchor across a late reply.
  panel.cancelSourceRead?.();
  let close;
  if (!refresh) {
    panel.wechatOrigin = chat && trigger?.isConnected ? { trigger, top: trigger.getBoundingClientRect().top } : null;
    close = dismissControl("evidence-close", { label: t("Close source context"), legacyText: t("Close ×") });
    close.onclick = closeEvidence;
    panel.replaceChildren(el("div", { class: "evidence-handle", "aria-hidden": "true" }),
      el("div", { class: chat ? "evidence-top wechat-top" : "evidence-top" }, [el("span", { text: heading }), close]));
  } else {
    const top = panel.querySelector(".evidence-top");
    close = top.querySelector(".evidence-close");
    top.firstElementChild.textContent = heading;
    while (top.nextSibling) top.nextSibling.remove();
  }
  panel.onscroll = null;
  if (!fromList && line.text.trim()) panel.appendChild(el("div", { class: "evidence-claim" }, [
    el("small", { text: t("On this page") }), el("div", { html: markedSpan(line.text, span?.claim) })]));
  if (numbers.length > 1) {
    const select = el("select", { class: "evidence-source-select", "aria-label": t("Source for this line") }, numbers.map(n => el("option", { value: n, text: chipLabel(r, n) })));
    select.value = source.n;
    select.onchange = () => openEvidence(r, select.value, trigger);
    panel.insertBefore(select, panel.querySelector(".evidence-claim"));
  }
  const web = isWebSource(sourceKey) ? webSource(sourceKey, context) : null, unnamed = sourceUnnamed(sourceKey, context);
  // A web source says which page, on which site, read when (rc35 hunt: its card said nothing at all).
  const webDay = web && (context?.captured_at || /\b\d{4}-\d{2}-\d{2}\b/.exec(source.text.slice(sourceKey.length))?.[0] || "");
  if (!chat && !["gmail", "outlook"].includes(context?.source))
    panel.appendChild(el("div", { class: "evidence-identity" }, web ? [
    el("p", { class: "evidence-meta", text: [t("Web"), web.site, webDay && fmtDate(webDay)].filter(Boolean).join(" · ") }),
    el("p", { class: "evidence-subject", text: web.title })] : [
    el("p", { class: "evidence-meta", text: context && !unnamed
      ? [sourceIdentity(context), sourceChannel(context.source), context.time && fmtTime(context.time)].filter(Boolean).join(" · ")
      : chipLabel(r, source.n) }),
    context && !unnamed && !/^(gmail|outlook)$/.test(context.source) ? el("p", { class: "evidence-subject", text: context.subject || REM.conversations?.[context.thread]?.subject || "" }) : null]));
  // From a line to its row in the page's source list, and back with the row's "Cited N×" (#3104).
  const band = trigger?.closest?.(".deep-sources") ? null : document.getElementById?.("sources")?.closest?.(".deep-sources");
  if (!chat && band?.reveal && r.path === CITES.from && numbers.some(n => document.getElementById("src-" + String(n).toLowerCase()))) {
    const show = el("button", { type: "button", class: "btn-action evidence-in-sources", text: t("Show in sources") });
    show.onclick = () => { closeEvidence(); band.closest("details")?.setAttribute("open", ""); band.reveal(numbers); };
    panel.appendChild(show);
  }
  const sessionSource = sourceId(source.text, source.plain);
  const session = (REM.records || []).find(record => record.category === "sessions" && record.session_messages?.some(message => message.source === sessionSource));
  if (!hiddenChat && session && session.path !== r.path) {
    const message = session.session_messages.find(message => message.source === sessionSource);
    const link = el("a", { class: "evidence-session-link", href: href(session) + "&h=" + message.id, text: t("Open session transcript →") });
    link.onclick = closeEvidence;
    panel.appendChild(link);
  }
  if (hiddenChat) {
    panel.appendChild(el("p", { class: "evidence-unavailable", text: t("Original excerpts are hidden until you show labelled passages.") }));
  } else if (context) {
    // `co fetch`'s own URL:/Title: lines repeat what the card's head already says.
    const shown = web ? excerpt.replace(/^(?:(?:URL|Title|Status):[^\n]*\n)+\s*/, "") : excerpt;
    const text = shown + (context.truncated ? "…" : ""), quote = el("blockquote", { html: markedSpan(text, span?.source) });
    const original = web ? { ...context, source: "", captured_at: "" } : context;
    if (privacyLevel !== "public") {
      panel.appendChild(citedMessages(r, original, quote, sessionSource));
    } else if (publicClosing()) {
      panel.appendChild(el("p", { class: "evidence-unavailable", text: t("Original hidden in Public only.") }));
    } else {
      // Reveal just this citation. Never switch the notebook to Show all or hydrate nearby mail.
      const reveal = el("button", { class: "btn-action", type: "button", text: t("Show this original only") });
      const notice = el("div", { class: "private-hidden-notice" });
      if (numbers.length < 2 && /^(gmail|outlook)$/.test(context.source))
        notice.appendChild(el("p", { class: "evidence-meta", text: chipLabel(r, source.n) }));
      notice.appendChild(reveal);
      reveal.onclick = () => {
        if (!notice.isConnected || !panel.contains(notice) || panel.parentElement.hidden || publicClosing()) return;
        const card = evidenceOriginal(original, quote);
        card.classList.add("revealed-source");
        // Keep the next tap off the sender link that would otherwise replace this button.
        const status = el("p", { class: "evidence-meta", role: "status", text: t("Only this original is visible.") });
        status.style.minHeight = "var(--control-size)";
        reveal.replaceWith(status);
        notice.className = "source-reveal-status";
        notice.after(card);
        close.focus({ preventScroll: true });
        scrollEvidenceSpan(panel);
      };
      panel.appendChild(notice);
    }
    if (web) panel.appendChild(webLink(sourceKey));
  } else if (source.text && !sourceId(source.text, source.plain)) {
    panel.appendChild(el("p", { class: "evidence-description", text: source.text }));
  } else panel.append(...missingOriginal(r, number, trigger, { fromList, missing }, sourceId(source.text, source.plain)));
  // The card's own words (who, when, what the source is) in the reader's form; the quoted original stays as written.
  panel.querySelectorAll(".evidence-identity, .evidence-description").forEach(tidyText);
  evidenceTrigger = trigger;
  panel.parentElement.hidden = false;
  document.body.classList.add("evidence-open");
  evidenceLayout();
  panel.scrollTop = 0;
  close.focus({ preventScroll: true });
  if (context?.source === "wechat") {
    panel.querySelector(".wechat-history")?.activate();
    return true;
  }
  const anchor = context && panel.querySelector(".source-thread [aria-current=true]");
  if (anchor && anchor.offsetTop > panel.clientHeight / 2) panel.scrollTop = anchor.offsetTop - 96;
  scrollEvidenceSpan(panel);
  return true;
}
// A saved copy and a failed attempt mean different things. Keep recovery scoped
// to the visible card, even when several citations share one trigger (#3987).
function readRetained(status, query, show, visible = () => true) {
  const card = new AbortController(), reader = REM;
  let timer, attempts = 0;
  const current = () => !card.signal.aborted && reader === REM && status.isConnected &&
    !status.closest("[hidden]") && liveHere() && visible();
  const panel = evidencePanel();
  panel.cancelSourceRead = () => {
    clearTimeout(timer);
    card.abort();
    delete panel.cancelSourceRead;
  };
  function recover(retryAfter) {
    if (!current()) return;
    status.textContent = t("Connection interrupted. Reconnecting…");
    const delay = [750, 2500, 10000, 30000][Math.min(attempts++, 3)];
    const wait = Number(retryAfter) * 1000 || Date.parse(retryAfter) - Date.now();
    timer = setTimeout(load, Math.max(delay, wait || 0));
    if (wait > 0) return;
    window.addEventListener("online", load, { once: true, signal: card.signal });
  }
  async function load() {
    clearTimeout(timer);
    window.removeEventListener("online", load);
    if (!current()) return;
    let reply, data;
    const request = new AbortController(), abort = () => request.abort();
    const timeout = setTimeout(abort, 10000);
    card.signal.addEventListener("abort", abort);
    try {
      reply = await fetch("/rem/source?" + query, { signal: request.signal, cache: "no-store" });
      if (reply.ok && !reply.redirected && reply.headers.get("Content-Type")?.includes("application/json")) data = await reply.json();
    } catch {
      return recover();
    } finally {
      clearTimeout(timeout);
      card.signal.removeEventListener("abort", abort);
    }
    if (!current()) return;
    if (reply.status >= 500 || [408, 429].includes(reply.status)) return recover(reply.headers.get("Retry-After"));
    show(reply, data);
  }
  queueMicrotask(load);
}
function readOriginal(status, id, show) {
  readRetained(status, "id=" + encodeURIComponent(id), (reply, data) => {
    if (reply.status === 404) return show(null);
    if (reply.ok && typeof data?.excerpt === "string" && data.excerpt) return show(data);
    status.textContent = t([401, 403].includes(reply.status)
      ? "Access to this original is restricted." : "This original is unavailable.");
  });
}
function missingOriginal(r, number, trigger, options, id) {
  const parts = [];
  // WKWebView uses a private URL scheme with no HTTP source endpoint.
  const onlineReader = liveHere() && ["http:", "https:"].includes(location.protocol);
  if (id && onlineReader && !options.missing) {
    const status = el("p", { class: "evidence-unavailable", role: "status", text: t("Getting the original…") });
    readOriginal(status, id, context => {
      if (context) {
        (REM.source_context = REM.source_context || {})[id] = context;
        document.getElementById("src-" + number.toLowerCase())?.showWechat?.(id, context);
      }
      openEvidence(r, number, trigger, { ...options, missing: !context, refresh: true });
    });
    return [status];
  }
  const web = /^https?:\/\//.test(id || "");
  parts.push(el("p", { class: "evidence-unavailable", text: t(web ? "REM kept this link, not a copy of the page." : onlineReader
    ? "REM did not keep a copy of this source." : "The original isn't in this snapshot.") }));
  if (web) parts.push(webLink(id));
  return parts;
}
function webLink(id) {
  return el("a", { class: "btn-action evidence-web", href: id, target: "_blank", rel: "noopener noreferrer", text: t("Open the web page") + " ↗" });
}
function evidenceControls(panel) {
  return [...panel.querySelectorAll('a[href], button, input, select, textarea, summary, [tabindex]')].filter(node =>
    !node.matches(":disabled, [aria-disabled='true']") && node.tabIndex >= 0 &&
    !node.closest("[hidden], [inert], [aria-hidden='true']") && node.getClientRects().length && getComputedStyle(node).visibility === "visible");
}
document.addEventListener("keydown", event => {
  const panel = document.getElementById("evidence-panel");
  if (!panel || panel.parentElement.hidden || document.querySelector("dialog:modal")) return;
  if (event.key === "Escape") { event.preventDefault(); closeEvidence(); }
  if (event.key !== "Tab" || innerWidth >= 1100) return;
  const controls = evidenceControls(panel);
  if (!controls.length) { event.preventDefault(); panel.focus(); return; }
  const first = controls[0], last = controls.at(-1);
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
  if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
});
window.addEventListener("hashchange", closeEvidence);
window.addEventListener("hashchange", () => {
  document.getElementById("conversation-dialog")?.close();
});
window.addEventListener("resize", evidenceLayout);
// The organisation page's time line follows the window.
window.addEventListener("resize", () => fitNames());
// Soft hyphens are layout: a copied name is the name.
document.addEventListener("copy", event => {
  const text = String(getSelection());
  if (!text.includes("\u00ad") || !event.clipboardData) return;
  event.clipboardData.setData("text/plain", text.replace(/\u00ad/g, ""));
  event.preventDefault();
});
// The projects directory's month labels are re-measured against Today after a resize.
for (const kind of ["pointerover", "focusin"]) document.addEventListener(kind, paTipShow);
for (const kind of ["pointerout", "focusout", "scroll"]) document.addEventListener(kind, paTipHide, true);
// Fixed positioning and measured bounds keep even an unbroken source id on a phone.
function hideCitationTip() { document.getElementById("citation-tip")?.remove(); }
function showCitationTip(event) {
  const cite = event.target.closest("a.cite");
  if (!cite || !cite.title) return;
  hideCitationTip();
  const tip = el("div", { id: "citation-tip", class: "citation-tip", role: "tooltip", text: cite.title });
  document.body.appendChild(tip);
  const bounds = cite.getBoundingClientRect();
  tip.style.left = Math.max(12, Math.min(bounds.left, innerWidth - tip.offsetWidth - 12)) + "px";
  tip.style.top = Math.max(12, Math.min(bounds.bottom + 8, innerHeight - tip.offsetHeight - 12)) + "px";
}
document.addEventListener("pointerover", showCitationTip);
document.addEventListener("focusin", showCitationTip);
document.addEventListener("pointerout", hideCitationTip);
document.addEventListener("focusout", hideCitationTip);
document.addEventListener("click", hideCitationTip);
window.addEventListener("resize", hideCitationTip);
window.addEventListener("scroll", hideCitationTip, true);
window.addEventListener("hashchange", hideCitationTip);
// A citation chip opens its source beside the page and never navigates. Its link names the page whose Sources list
// defines the number, which may not be the page on screen (a relation card, a quoted line). Navigating was the
// fallback whenever that page was not in the snapshot or the card could not open, and the owner landed on someone
// else's page while reading a project (#3165, deep hunt 2026-11-19). Navigation is stopped first; a page that is
// not here says so in the card.
document.addEventListener("click", e => {
  const citation = e.target.closest("a.cite");
  if (!citation) return;
  e.preventDefault();
  const url = new URL(citation.href);
  const params = new URLSearchParams(url.hash.slice(1));
  const path = params.get("r"), number = (params.get("h") || "").replace(/^src-/, "");
  const r = byPath(path);
  if (r) openEvidence(r, number, citation);
  else openMissingSource(number, citation);
});
// The source card for a chip whose page is not in this snapshot (a private or unlisted page): it says so, no jump.
function openMissingSource(number, trigger) {
  const panel = evidencePanel(), close = dismissControl("evidence-close", { label: t("Close source context"), legacyText: t("Close ×") });
  panel.onscroll = null;
  close.onclick = closeEvidence;
  panel.replaceChildren(el("div", { class: "evidence-handle", "aria-hidden": "true" }),
    el("div", { class: "evidence-top" }, [el("span", { text: t("Source {n}", { n: number.toUpperCase() }) }), close]),
    el("p", { class: "evidence-unavailable", text: t("The page this source belongs to isn't in this snapshot.") }));
  evidenceTrigger = trigger;
  panel.parentElement.hidden = false;
  document.body.classList.add("evidence-open");
  evidenceLayout();
  close.focus({ preventScroll: true });
  return true;
}

const qInput = document.getElementById("q");
const qClear = document.getElementById("q-clear");
let qTimer = null;
let returningFromSearch = false;
// Keep the record (including its directory return link) below a single search
// entry. A pasted search URL has no known in-reader predecessor.
function updateReaderSearch(query) {
  clearTimeout(qTimer);
  const searching = !!route().query;
  if (!query) {
    if (!searching) return;
    if (history.state?.remSearch) {
      // Two clears can arrive before the first history traversal completes.
      if (returningFromSearch) return;
      returningFromSearch = true;
      window.addEventListener("popstate", () => { returningFromSearch = false; }, { once: true });
      history.back();
      return;
    }
    history.replaceState(null, "", "#view=memory");
  } else {
    const next = "#q=" + encodeURIComponent(query);
    if (location.hash === next) return;
    if (searching) history.replaceState(history.state?.remSearch ? { remSearch: true } : null, "", next);
    else history.pushState({ remSearch: true }, "", next);
  }
  render();
}
qInput.addEventListener("input", e => {
  clearTimeout(qTimer);
  if (e.isComposing) return;
  const origin = location.hash;
  qTimer = setTimeout(() => {
    if (location.hash !== origin) return;
    updateReaderSearch(e.target.value.trim());
  }, 90);
});
qInput.addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.isComposing) {
    clearTimeout(qTimer);
    const q = qInput.value.trim();
    updateReaderSearch(q);
    if (innerWidth <= 640) { qInput.blur(); document.body.classList.remove("searching"); }
  }
});
qClear.addEventListener("click", () => { qInput.value = ""; updateReaderSearch(""); qInput.focus(); });

const rail = document.querySelector(".rail");
// The rail refits when the window changes height, and when it crosses to or from the phone's sheet (#3091).
window.addEventListener("resize", fitRail);
const toggle = document.querySelector(".nav-toggle");
function closeNav() { rail.dataset.open = "false"; toggle.setAttribute("aria-expanded", "false"); }
toggle.addEventListener("click", () => {
  const open = toggle.getAttribute("aria-expanded") !== "true";
  // The sheet starts under the header row, wherever the page has scrolled it.
  document.getElementById("rail-menu").style.setProperty("--sheet-top", Math.max(0, rail.getBoundingClientRect().bottom) + "px");
  rail.dataset.open = String(open); toggle.setAttribute("aria-expanded", String(open));
  if (open) document.querySelector("#nav a")?.focus();  // the sheet opens above the tab bar: focus moves into it
});
document.querySelector(".skip").addEventListener("click", e => { e.preventDefault(); document.getElementById("main").focus(); });
document.getElementById("nav").addEventListener("click", e => {
  if (e.target.closest("a")) { closeNav(); document.getElementById("main").focus(); }
});
// 更多 closes when you click anywhere else; on a phone the search bar folds away once it is empty and left.
document.addEventListener("click", e => {
  const menu = document.getElementById("rail-more");
  if (menu && !menu.hidden && !e.target.closest("#rail-more")) { menu.hidden = true; document.querySelector(".nav.more")?.setAttribute("aria-expanded", "false"); }
});
qInput.addEventListener("blur", () => { setTimeout(() => { if (document.activeElement !== qInput && document.activeElement !== qClear) document.body.classList.remove("searching"); }, 120); });
document.addEventListener("keydown", e => {
  if (e.key === "Escape") {
    if (e.defaultPrevented || document.querySelector("dialog[open]")) return;
    if (document.activeElement === qInput) {
      if (qInput.value) { qInput.value = ""; updateReaderSearch(""); } else qInput.blur();
      return;
    }
    if (rail.dataset.open === "true") {
      e.preventDefault();
      closeNav();
      toggle.focus();
    }
  }
  if (e.key === "/" && !e.ctrlKey && !e.metaKey && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) {
    document.body.classList.add("searching");
    e.preventDefault(); qInput.focus();
  }
});
// ---- Command palette (⌘K / Ctrl+K) and Today's keys ---------------------------
// Search people, organisations, projects and pages, or run Today's actions.
function subsequenceScore(word, text) {
  let score = 0, at = -1, run = 0;
  for (const ch of word) {
    const found = text.indexOf(ch, at + 1);
    if (found < 0) return -1;
    run = found === at + 1 ? run + 1 : 0;
    score += 1 + run * 2 + (found === 0 || /[\s\-_/·(]/.test(text[found - 1]) ? 3 : 0);
    at = found;
  }
  return score;
}
// Every word must appear in order inside the text; the words themselves may come in any order.
function fuzzyScore(query, text) {
  const plain = value => value.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  const words = plain(query).split(/\s+/).filter(Boolean), lower = plain(text);
  if (!words.length) return 0;
  let total = 0;
  for (const word of words) {
    const score = subsequenceScore(word, lower);
    if (score < 0) return -1;
    total += score + (lower.includes(word) ? word.length * 3 : 0);
  }
  return total - lower.length / 100;
}
let paletteRecent = [];
readerStorage("co-rem-palette-recent").then(saved => { paletteRecent = saved ? JSON.parse(saved) : []; });
function rememberPick(id) {
  paletteRecent = [id, ...paletteRecent.filter(item => item !== id)].slice(0, 6);
  readerStorage("co-rem-palette-recent", JSON.stringify(paletteRecent));
}
// A snapshot keeps no mark (markThread), so the palette does not offer one there: a command that does nothing
// would read as a mark that failed (#3018).
function todayActions() {
  return todayGroups(threadEntries().filter(entry => !isDone(entry))).flatMap(({ r }) => {
    const name = threadWho(r);
    return [{ id: "reply:" + r.path, label: t("Draft a reply to {name}", { name }), hint: t("Today"), run: () => onTodayCard(r.path, card => card.reply()) },
      liveHere() ? { id: "done:" + r.path, label: t("Mark {name} done", { name }), hint: t("Today"), run: () => onTodayCard(r.path, card => card.markDone()) } : null].filter(Boolean);
  });
}
function paletteItems() {
  const go = link => () => { location.hash = link; };
  const pages = [["Calendar", "#view=agenda"], ["Waiting on you", "#view=open"], ["Memory changes", "#view=changes"]]
    .map(([title, link]) => [t(title), link]).concat(memoryCategories().map(c => [label(c), "#c=" + c]), [[graphT("Knowledge graph"), "#view=graph"]])
    .map(([title, link]) => ({ id: "page:" + link, label: t("Open {page}", { page: title }), hint: t("Page"), run: go(link) }));
  const skinSettings = { id: "skin:settings", label: t("Choose a skin"), hint: t("Settings"), run: () => {
    openSettings();
    document.querySelector('#settings .skin-switch [aria-checked="true"]').focus();
  } };
  const themes = [["light", "Light"], ["dark", "Dark"], ["auto", "Auto"]].map(([m, n]) => ({ id: "theme:" + m, label: t("Theme") + ": " + t(n), hint: t("Theme"), run: () => setTheme(m) }));
  const privs = privacyLevels().map(lv => ({ id: "privacy:" + lv, label: t("Privacy") + ": " + t(PRIVACY_WORDS[lv][0]), hint: t("Privacy"), run: () => setPrivacy(lv) }));
  const records = listedRecords().filter(r => ["people", "orgs", "agents", "devices", "projects", "knowledge", "keys", "skills", "decisions", "principles", "sessions"].includes(r.category) && !publicClosedRecord(r))
    .map(r => ({ id: "r:" + r.path, label: r.title, hint: singular(r.category), run: go(href(r)) }));
  return [...(publicClosing() ? [] : todayActions()), ...pages, skinSettings, ...themes, ...privs, ...records];
}
function paletteResults(query, items) {
  if (!query.trim()) {
    const byId = new Map(items.map(item => [item.id, item]));
    const recent = paletteRecent.map(id => byId.get(id)).filter(Boolean).map(item => ({ ...item, recent: true }));
    return [...recent, ...items.filter(item => !paletteRecent.includes(item.id) && !item.id.startsWith("r:"))].slice(0, 12);
  }
  return items.map(item => ({ item, score: fuzzyScore(query, item.label) + (paletteRecent.includes(item.id) ? 2 : 0) }))
    .filter(row => row.score >= 0).sort((a, b) => b.score - a.score).slice(0, 12).map(row => row.item);
}
function onTodayCard(path, act) {
  const group = todayGroups(threadEntries().filter(entry => !isDone(entry))).find(group => group.r.path === path);
  if (group) act(personCard(group, true, 1, 0));
}
// A closed dialog leaves the page in its "close" event, which the browser fires a task later. Until then its node is
// still here: only an open one may stop a second ⌘K, or ⌘K right after a pick or Esc did nothing at all.
function dropClosed(id) {
  const old = document.getElementById(id);
  if (old?.open) return false;
  old?.remove();
  return true;
}
function openPalette() {
  if (!dropClosed("palette")) return;
  const items = paletteItems();
  const input = el("input", { type: "text", role: "combobox", "aria-expanded": "true", "aria-controls": "palette-list", autocomplete: "off", spellcheck: "false",
    "aria-label": t("Search or run a command"), placeholder: t("Search people, projects, pages — or type an action") });
  const list = el("ul", { id: "palette-list", role: "listbox" });
  const close = dismissControl("ibtn palette-dismiss");
  const dialog = el("dialog", { id: "palette", class: "palette", "aria-label": t("Command palette") }, [input, close, list,
    el("p", { class: "palette-foot", text: t("↑↓ move · Enter open · Esc close") })]);
  close.onclick = () => dialog.close();
  let shown = [], active = 0;
  const mark = () => {
    [...list.children].forEach((node, i) => node.setAttribute("aria-selected", String(i === active)));
    list.children[active]?.scrollIntoView({ block: "nearest" });
    input.setAttribute("aria-activedescendant", shown.length ? "palette-" + active : "");
  };
  const pick = item => { rememberPick(item.id); dialog.close(); item.run(); };
  const draw = () => {
    shown = paletteResults(input.value, items);
    list.replaceChildren(...shown.map((item, i) => {
      const option = el("li", { role: "option", id: "palette-" + i }, [el("span", { class: "pl", text: item.label }), el("span", { class: "ph", text: item.recent ? t("Recent") : i && !shown[i - 1].recent && shown[i - 1].hint === item.hint ? "" : item.hint })]);
      option.onclick = () => pick(item);
      option.onmousemove = () => { if (active !== i) { active = i; mark(); } };
      return option;
    }));
    if (!shown.length) list.appendChild(el("li", { class: "palette-empty", text: t("Nothing matches") }));
    mark();
  };
  input.oninput = () => { active = 0; draw(); };
  input.addEventListener("keydown", event => {
    if ((event.key === "ArrowDown" || event.key === "ArrowUp") && shown.length) {
      event.preventDefault();
      active = (active + (event.key === "ArrowDown" ? 1 : shown.length - 1)) % shown.length;
      mark();
    }
    if (event.key === "Enter" && shown[active]) { event.preventDefault(); pick(shown[active]); }
  });
  dialog.addEventListener("click", event => {
    if (event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
  });
  // Closing a dialog returns the focus by itself, before the picked command runs; the command may then move it.
  dialog.addEventListener("close", () => dialog.remove());
  document.body.appendChild(dialog);
  dialog.showModal();
  draw();
  input.focus();
}
const SHORTCUTS = [["J / K", "Next or previous card"], ["S", "Skip to the next card"], ["E", "Mark done (the card in focus)"], ["R", "Reply"], ["⌘K", "Search or run a command"], ["/", "Search"], ["?", "These shortcuts"], ["Esc", "Close"]];
function openShortcuts() {
  if (!dropClosed("shortcuts")) return;
  const close = dismissControl("btn-quiet", { legacyText: t("Close") });
  const dialog = el("dialog", { id: "shortcuts", class: "palette shortcuts", "aria-labelledby": "shortcuts-title" }, [
    el("h2", { id: "shortcuts-title", text: t("Keyboard shortcuts") }),
    el("dl", {}, SHORTCUTS.flatMap(([keys, what]) => [el("dt", {}, [el("kbd", { text: keys })]), el("dd", { text: t(what) })])), close]);
  close.onclick = () => dialog.close();
  dialog.addEventListener("click", event => { if (event.target === dialog) dialog.close(); });
  dialog.addEventListener("close", () => dialog.remove());
  document.body.appendChild(dialog);
  dialog.showModal();
}
function typingIn(target) {
  return !!target?.closest?.("input, textarea, select, [contenteditable='true'], [contenteditable='']");
}
// Walk the same ordered requests on the keyboard as on screen.
function todayKey(key) {
  const rows = [...document.querySelectorAll(".home-waiting .waiting-row")];
  if (!rows.length) return false;
  const index = rows.findIndex(row => row.contains(document.activeElement));
  if (["j", "k", "s"].includes(key)) {
    const next = index < 0 ? (key === "k" ? rows.length - 1 : 0)
      : (index + (key === "k" ? -1 : 1) + rows.length) % rows.length;
    rows[next].querySelector(".waiting-subject").focus();
    return true;
  }
  if (index < 0) return false;
  const action = key === "e" ? rows[index].querySelector(".waiting-check:enabled")
    : rows[index].querySelector(".waiting-action") || rows[index].querySelector(".waiting-subject");
  action?.click();
  return !!action;
}
document.addEventListener("keydown", event => {
  if ((event.metaKey || event.ctrlKey) && !event.altKey && event.key.toLowerCase() === "k") { event.preventDefault(); openPalette(); return; }
  if (event.metaKey || event.ctrlKey || event.altKey || event.defaultPrevented || typingIn(event.target) || document.querySelector("dialog[open]")) return;
  if (event.key === "?") { event.preventDefault(); openShortcuts(); return; }
  if (event.key === "Escape" && typeof todayOpen !== "undefined" && todayOpen) { openToday(todayOpen); return; }
  const key = event.key.toLowerCase();
  if (key === "e" && event.repeat) return;  // a held E is one press: Undo brings back one card, not a deck
  if (railActive() === "today" && ["j", "k", "e", "r", "s"].includes(key) && todayKey(key)) event.preventDefault();
});
if (!/Mac|iPhone|iPad/.test(navigator.platform || "")) SHORTCUTS[4][0] = "Ctrl K";
document.querySelector(".search .kbd").textContent = SHORTCUTS[4][0];
document.querySelector(".search .kbd").onclick = openPalette;
// The language button is named from the first paint: the first render waits for the saved choices, and the
// button must not sit empty until then. It is called here, with the header's other load-time wiring.
renderLangToggle();
// ---- Languages ---------------------------------------------------------------
// A page read in another language. Translations are made by co ai on the Host
// (rem/translate.py) and cached beside the notebook; the page as written stays
// the record. A snapshot offers only the translations it carries; the live
// reader (served by rem_http.py) can ask the Host for any language.
// The menu offers the owner's own languages first (languages.py: detected from
// their mail and sessions, or `co rem config set languages`), then on a person
// the languages they speak, then the rest under "Other…". The page's own
// language is not offered: "As written" is that.
const READ_LANGUAGES = ["en", "zh", "zh-TW", "ja", "ko", "es", "fr", "de"];
function nativeName(tag) { return new Intl.DisplayNames([tag], { type: "language" }).of(tag) || tag; }
function languageBar(r) {
  const cached = Object.keys(r.translations || {});
  const offered = tag => tag !== r.written_in && (REM.live || cached.includes(tag));
  const yours = [...new Set(REM.your_languages || [])].filter(offered);
  const theirs = [...new Set(r.speaks || [])].filter(tag => offered(tag) && !yours.includes(tag));
  const rest = [...new Set([...READ_LANGUAGES, ...cached])].filter(tag => offered(tag) && !yours.includes(tag) && !theirs.includes(tag));
  if (!yours.length && !theirs.length && !rest.length) return null;
  const option = (tag, prefix) => el("option", { value: tag, text: t(prefix || "") + nativeName(tag) + (cached.includes(tag) ? "" : " · " + t("Translate with co ai")) });
  const select = el("select", { "aria-label": t("Read this page in") }, [el("option", { value: "", text: t("As written") }),
    ...yours.map(tag => option(tag)), ...theirs.map(tag => option(tag, "Their language: ")),
    rest.length ? el("optgroup", { label: t("Other…") }, rest.map(tag => option(tag))) : null]);
  select.value = r.shown || "";
  const status = el("span", { class: "lang-status", role: "status" });
  select.onchange = () => readIn(r, select.value, status, select);
  return el("div", { class: "lang-bar" }, [el("span", { text: t("Read in") }), select, status]);
}
async function readIn(r, tag, status, select) {
  if (!tag || r.translations?.[tag]) return showLanguage(r, tag);
  select.disabled = true;
  status.textContent = t("Translating with co ai… this takes a minute or two.");
  let answer = await askHost({ page: r.path, language: tag });
  while (answer.state === "running") {
    await new Promise(done => setTimeout(done, 2000));
    answer = await askHost({ page: r.path, language: tag });
  }
  select.disabled = false;
  if (answer.state === "failed") { status.textContent = t("Not translated: ") + answer.error; return; }
  (r.translations ||= {})[tag] = answer.text;
  showLanguage(r, tag);
}
function askHost(body) {
  return fetch("/rem/translate", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) })
    .then(response => response.status === 401 ? { state: "failed", error: t("Your session expired. Reload the page.") } : response.json())
    .catch(() => ({ state: "failed", error: t("REM is not answering right now. Try again in a moment.") }));
}
function swapLanguage(r, tag) {
  const shown = tag && r.translations?.[tag] ? tag : "";
  if ((r.shown || "") === shown) return;
  r.original ??= r.text;
  r.text = shown ? r.translations[shown] : r.original;
  r.shown = shown;
}
function showLanguage(r, tag) {
  r.readLanguage = tag;
  swapLanguage(r, tag);
  render();
}

// ---------- a newer render (2026-11-09) ----------
// The Host answers with the page it saved at once and renders a newer one behind
// it. The page reloads onto that through one door, which keeps the view, the
// scroll and open sections; it never reloads over a draft being written, and
// offers a quiet link instead.
const RELOAD_STATE = "co-rem-reload";
const editedFields = new WeakSet();
// A reply being written, or the answer typed into one of its slots.
const EDITABLE = "textarea, [contenteditable], .owner-slot input";
document.addEventListener("input", event => {
  if (event.target.matches?.(EDITABLE)) editedFields.add(event.target);
}, true);
function unsavedDraft() {
  return [...document.querySelectorAll(EDITABLE)]
    .some(node => editedFields.has(node) && (node.value ?? node.textContent).trim());
}
// Only a newer render: an older or equal one (a build that crashed midway) is no reason to reload.
function reloadChoice({ latest, asOf, typing, unsaved }) {
  if (!latest?.as_of || !(new Date(latest.as_of) > new Date(asOf)) || typing) return null;
  return unsaved ? "offer" : "reload";
}
// A section is known by its id, else by its summary; positions move when a render adds rows.
function detailsKey(node) { return node.id ? "#" + node.id : node.querySelector("summary")?.textContent || ""; }
function viewState() {
  return { hash: location.hash, y: scrollY, fields: keptFields(),
    talks: [...OPEN_TALKS].map(([key, panel]) => [key, panel.talkBegin]),
    revealedSessions: [...document.querySelectorAll("[data-revealed-session]")].map(node => node.dataset.revealedSession),
    open: [...document.querySelectorAll("details")].filter(node => node.open).map(detailsKey).filter(Boolean) };
}
// Every field the owner types into carries a stable key (data-keep: the slot, the talk, the review);
// its words, caret and focus ride through a redraw.
function keptFields() {
  return [...document.querySelectorAll("[data-keep]")].filter(node => editedFields.has(node)).map(node => ({
    key: node.dataset.keep, value: node.value, focused: node === document.activeElement,
    start: node.selectionStart ?? null, end: node.selectionEnd ?? null }));
}
function restoreFields(fields) {
  for (const field of fields || []) {
    const node = [...document.querySelectorAll("[data-keep]")].find(other => other.dataset.keep === field.key);
    if (!node) continue;
    editedFields.add(node);
    if (node.value !== field.value) { node.value = field.value; node.dispatchEvent(new Event("input", { bubbles: true })); }
    if (field.focused) { node.focus({ preventScroll: true }); if (field.start !== null) node.setSelectionRange(field.start, field.end); }
  }
}
// Unsent words a redraw could not put back: an edited field in the page with no stable key.
function unkeptWords() {
  const main = document.getElementById("main");
  return [...document.querySelectorAll(EDITABLE)].some(node => main?.contains(node) && !node.dataset.keep
    && editedFields.has(node) && (node.value ?? node.textContent).trim());
}
// A redraw after a sync keeps what the reader opened and where they were. It waits while
// they type or hold unsent words: threadStates is current, and the next render shows it.
// A wait leaves the page behind the notebook, so one quiet mark says 有更新 until it draws.
let redrawSkipped = false, reopenByPosition = false;
function redraw() {
  if (typingIn(document.activeElement) || unsavedDraft()) { redrawSkipped = true; markUpdatesWaiting(); return; }
  drawKeepingView();
}
// byPosition: after a language switch, sections are also reopened by place, since one without an id is known
// by its summary and that changes language. It is done before the scroll goes back.
function drawKeepingView(byPosition = reopenByPosition) {
  redrawSkipped = reopenByPosition = false;
  document.getElementById("updates-waiting")?.remove();
  const state = viewState(), open = byPosition ? [...document.querySelectorAll("#main details")].map(node => node.open) : null;
  render();
  const sections = open ? document.querySelectorAll("#main details") : [];
  if (open && sections.length === open.length) sections.forEach((node, i) => { node.open = open[i]; });
  restoreView(state);
}
// Clicking it draws now and puts typed words back where they were (viewState carries them). A field
// it could not put back holds the mark until that field is done. Pressing it leaves focus in the field.
function markUpdatesWaiting() {
  if (document.getElementById("updates-waiting")) return;
  const mark = el("button", { id: "updates-waiting", type: "button", class: "updates-waiting", text: t("Updates waiting"),
    title: t("Shows when you finish writing. Click to show it now.") });
  mark.onmousedown = event => event.preventDefault();
  mark.onclick = () => { if (!unkeptWords()) drawKeepingView(); };
  document.body.appendChild(mark);
}
// Leaving the field, or the draft being sent or cleared, draws what waited.
function settleRedraw() {
  if (redrawSkipped) setTimeout(redraw, 0);
}
document.addEventListener("focusout", settleRedraw);
setInterval(settleRedraw, 3000);
function reloadOnto() {
  try {
    sessionStorage.setItem(RELOAD_STATE, JSON.stringify(viewState()));
  } catch (error) {
    // Blocked storage: the reload still lands on the same view, at the top.
  }
  location.reload();
}
let pendingRestore = (() => {
  try {
    const saved = JSON.parse(sessionStorage.getItem(RELOAD_STATE) || "null");
    sessionStorage.removeItem(RELOAD_STATE);
    // The row's panel nodes survived redraws, but a newer document needs to reopen them before rendering rows.
    if (saved?.hash === location.hash && liveHere()) {
      for (const [key, begin] of saved.talks || []) OPEN_TALKS.set(key, talkPanel(begin));
    }
    return saved;
  } catch (error) {
    return null;
  }
})();
function restoreView(state) {
  if (!state || state.hash !== location.hash) return false;
  const open = new Set(state.open || []);
  document.querySelectorAll("details").forEach(node => { if (open.has(detailsKey(node))) { node.open = true; node.fill?.(); } });
  // A deferred redraw after the search loses focus must keep an explicit Show.
  const revealed = new Set(state.revealedSessions || []);
  document.querySelectorAll(".session-curtain").forEach(node => {
    if (revealed.has(node.dataset.sessionDay)) node.querySelector("button").click();
  });
  restoreFields(state.fields);
  scrollTo(0, state.y || 0);
  return true;
}
function restoreAfterReload() {
  if (restoreView(pendingRestore)) pendingRestore = null;
}
function offerReload() {
  if (document.getElementById("newer-render")) return;
  const link = el("button", { id: "newer-render", type: "button", class: "btn-quiet", text: t("Newer page · Reload") });
  link.onclick = reloadOnto;
  document.getElementById("main").prepend(el("p", { class: "quiet-line", role: "status" }, [link]));
}
// After an upgrade the Host serves the old saved page until the new release has drawn its own, so a reload too
// early shows the old build again (Mac review of rc33). The page reloads only once the saved page is the
// installed release's; until then it says so and asks again every few seconds.
Object.assign(UI.zh, { "Switching to the new version…": "正在换到新版本…" });
function upgradeState(latest) {
  if (!latest?.installed || !REM?.release || latest.installed === REM.release) return "same";
  if (latest.release === latest.installed) return "ready";
  return latest.building ? "building" : "same";
}
function waitForNewBuild(again = false) {
  if (waitForNewBuild.dismissed || (waitForNewBuild.active && !again)) return;
  waitForNewBuild.active = true;
  waitForNewBuild.tries = (waitForNewBuild.tries || 0) + 1;
  if (!document.getElementById("upgrading")) {
    const dismiss = dismissControl("lang-act", { legacyText: "×" });
    dismiss.onclick = () => { waitForNewBuild.dismissed = true; waitForNewBuild.active = false; document.getElementById("upgrading")?.remove(); };
    document.body.appendChild(el("div", { id: "upgrading", class: "host-lost", role: "status" },
      [el("span", { id: "upgrading-words", text: t("Switching to the new version…") }), dismiss]));
  } else {
    const words = document.getElementById("upgrading-words");
    if (words) words.textContent = t("Switching to the new version…");
  }
  if (waitForNewBuild.tries > 45) {
    waitForNewBuild.active = false;
    document.getElementById("upgrading")?.remove();
    offerReload();
    return;
  }
  setTimeout(async () => {
    if (waitForNewBuild.dismissed) return;
    const latest = await readVersion();
    const st = upgradeState(latest);
    if (st === "ready") reloadOnto();
    else if (st === "building") waitForNewBuild(true);
    else { waitForNewBuild.active = false; document.getElementById("upgrading")?.remove(); }
  }, 4000);
}
async function reconnect() {
  const latest = await readVersion();
  if (upgradeState(latest) === "building") waitForNewBuild();
  else reloadOnto();
}
function readVersion() {
  return fetch("/rem/version").then(response => { hostFound(); return response.ok ? response.json() : null; }, () => { hostLost(); return null; });
}
function showRebuildState(latest) {
  const line = document.getElementById("rendered-at");
  if (!line || !latest) return;
  line.textContent = t("Updated") + " " + fmtTime(REM.as_of) + (latest.failed ? " · " + t("the newest rebuild failed") : "");
  if (latest.failed) line.title = t("Details: {path}", { path: latest.failed.log });
  else line.removeAttribute("title");
}
// The "Updating…" line the Host puts on a saved page stays only while a newer page is really being built.
function clearUpdating(latest) {
  // Found by the end of its id: the Host adds the line only to a stale page, and a current page names it nowhere.
  if (latest && !latest.building && latest.as_of === REM.as_of) document.querySelector('[id$="-updating"]')?.remove();
}
async function checkForNewerRender() {
  if (document.hidden) return;
  const latest = await readVersion();
  showRebuildState(latest);
  clearUpdating(latest);
  const busy = unsavedDraft() || !!document.activeElement?.matches("input, select");
  // An upgrade: reload onto the new build by itself once it is drawn, unless he is typing or has a draft.
  const upgrade = upgradeState(latest);
  if (upgrade === "ready") return busy ? offerReload() : reloadOnto();
  if (upgrade === "building") return waitForNewBuild();
  const choice = reloadChoice({ latest, asOf: REM.as_of, unsaved: unsavedDraft(),
    typing: !!document.activeElement?.matches("input, select") });
  if (choice === "reload") reloadOnto();
  else if (choice === "offer") offerReload();
}
if (REM?.live) {
  setTimeout(checkForNewerRender, 1000);
  setInterval(checkForNewerRender, 30000);
  // A snapshot has nothing to reconcile. Redrawing on its first focus can remove a link mid-click.
  window.addEventListener("focus", () => reconcileThreads().then(redraw));
  window.addEventListener("online", () => reconcileThreads().then(redraw));
}
document.addEventListener("keydown", ev => {
  if (ev.key !== "Escape") return;
  const tag = ev.target?.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || ev.target?.isContentEditable) return;
  if (document.querySelector("dialog[open]")) return;
  const cur = route();
  if (cur.view !== "open") return;
  if (cur.item) location.hash = openHref({ item: "" });
});

document.addEventListener("click", followListLink);
window.addEventListener("hashchange", render);
// CSS changes automatically with the skin. Keep the printed spec values in sync as well.
new MutationObserver(refreshSkinGuide).observe(document.documentElement, {
  attributes: true, attributeFilter: ["data-skin", "data-theme", "class"]
});
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", refreshSkinGuide);
matchMedia("(pointer: coarse)").addEventListener("change", refreshSkinGuide);
matchMedia("(prefers-reduced-motion: reduce)").addEventListener("change", refreshSkinGuide);
let guideFrame = 0;
window.addEventListener("resize", () => {
  if (route().view !== "skin-guide" || guideFrame) return;
  guideFrame = requestAnimationFrame(() => { guideFrame = 0; refreshSkinGuide(); });
});
// The privacy levels' page-wide wiring (#2840): close the menu, curtain whatever is drawn, lift a curtain.
document.addEventListener("click", event => { if (!event.target.closest?.(".privacy-level-host")) document.querySelector(".privacy-menu") && togglePrivacyMenu(false); });
document.addEventListener("click", event => {
  if (!event.target.closest?.(".display-menu-host")) document.querySelector(".display-pop") && toggleDisplayMenu(false);
});
window.addEventListener("keydown", event => {
  if (event.key !== "Escape") return;
  if (document.querySelector(".display-pop")) toggleDisplayMenu(false);
});
window.addEventListener("keydown", event => { if (event.key === "Escape" && document.querySelector(".privacy-menu")) togglePrivacyMenu(false); });
new MutationObserver(records => {
  for (const record of records) {
    // Words written into a passage that is covered (a translation arriving, a row refreshed in place) are covered too.
    const covered = privacyLevel === "cover" && record.addedNodes.length ? record.target.closest?.(".curtain:not(.lifted)") : null;
    if (covered && !record.target.closest(".frost") && !frostDrawn(covered)) coverCurtain(covered, !covered.classList.contains("curtain-more"));
    for (const node of record.addedNodes) applyPrivacy(node);
  }
}).observe(document.documentElement, { childList: true, subtree: true });
document.addEventListener("click", event => {
  const curtain = event.target.closest?.(".curtain:not(.lifted)");
  if (!curtain || privacyLevel !== "cover") return;
  event.preventDefault(); event.stopPropagation();
  liftCurtain(curtain);
}, true);
window.addEventListener("keydown", event => {
  const curtain = event.target.closest?.(".curtain:not(.lifted)");
  if (!curtain || privacyLevel !== "cover" || !["Enter", " "].includes(event.key)) return;
  event.preventDefault(); event.stopPropagation();
  liftCurtain(curtain);
}, true);
window.addEventListener("resize", refreshFocusExpansion);
readerStorage("co-rem-calm").then(calm => { if (calm === "calm") { document.documentElement.classList.add("calm"); if (REM) renderSettings(); } });
Promise.all([readerStorage("co-rem-ui-language"), readerStorage("co-rem-theme"), readerStorage("co-rem-privacy"), readerStorage("co-rem-people-columns"), readerStorage(doneStorageKey()), readerStorage(threadStorageKey()),
  readerStorage(notDoneStorageKey()), readerStorage(keptOpenStorageKey()), readerStorage("co-rem-org-columns"), readerStorage("co-rem-org-collapsed")]).then(async ([language, theme, privacy, columns, done, saved, notDone, kept, orgSaved, collapsed]) => {
  if (language === "zh" || language === "en") uiLanguage = language;
  peopleColumns = peopleColumnKeys(columns);
  orgTableColumns = orgSaved ? peopleColumnKeys(orgSaved, ORG_COLUMNS) : null;  // none saved: orgsView picks the default, sparse columns left out
  orgCollapsed = new Set((collapsed || "").split("\n").filter(Boolean));
  notDoneKeys = new Set(notDone ? JSON.parse(notDone) : []);
  keptOpen = kept ? JSON.parse(kept) : {};
  const fallback = saved ? JSON.parse(saved) : null;
  pendingThreads = fallback?.pending || Object.fromEntries((done ? JSON.parse(done) : []).map(key => [key, { state: "done" }]));
  notebookThreads = { ...REM.threads };
  threadStates = { ...(REM.live ? REM.threads : { ...REM.threads, ...fallback?.states }), ...pendingThreads };
  REM.threads = threadStates;
  await readerStorage(threadStorageKey(), JSON.stringify({ states: threadStates, pending: pendingThreads }));
  await readerStorage(doneStorageKey(), "[]");
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  // The level this device chose, else this computer's default (cover) or a shared or remote reader's (public).
  // A shared snapshot always starts at Public only, whatever this device chose before.
  setPrivacy(!REM?.shared && PRIVACY_LEVELS.includes(privacy) ? privacy : privacyDefault(), { save: false, redraw: false });
  try {
    render();
  } catch (error) {
    console.error(error.stack || error);
    const reload = el("button", {type: "button", text: uiLanguage === "zh" ? "页面没能打开 · 重新载入" : "This page could not open · Reload"});
    reload.onclick = reloadOnto;
    document.getElementById("main").replaceChildren(reload);
    return;
  }
  // Offline snapshots finish loading after the shell without navigation.
  if (!detailReady && !REM.detail_url) await loadDetails().then(render, () => {});
  if (REM.live) reconcileThreads().then(redraw);
});

function refreshVisibleConnections() {
  if (document.visibilityState === "visible" && (["today", "open", "connections"].includes(railActive()) || document.getElementById("settings").open))
    refreshConnections();
}
if (REM?.live) {
  window.addEventListener("focus", refreshVisibleConnections);
  window.addEventListener("hashchange", refreshVisibleConnections);
  setTimeout(refreshVisibleConnections, 0);
  setInterval(refreshVisibleConnections, 60000);
}

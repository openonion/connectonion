// ---- Privacy levels (#2840 slice 1; owner, 2026-11-19: «隐私级别过滤的那么一个按钮…跟翻译的按钮…在右上角…某些内容默认是蒙版或者
// 默认是消失的…分到一级二级三级») ----
// One source of truth, privacyLevel: "all" shows every labelled passage; "cover" (this computer's default) shows
// [personal] and keeps each [sensitive] passage behind a curtain lifted one at a time; "public" takes [personal] and
// [sensitive] out of the page entirely. The passage-only scope keeps the notebook's sections visible.
// :root carries hide-private for "public" (every existing rule reads it) and privacy-cover for "cover".
const PRIVACY_LEVELS = ["all", "cover", "passages", "public"];
Object.assign(UI.zh, { "Show all": "全部显示", "Cover sensitive": "遮敏感", "Public only": "只看公开", "Privacy": "隐私",
  "Personal and sensitive passages are shown.": "私人和敏感内容都显示。",
  "Sensitive passages are covered until tapped. Bot chats hide all labelled lines.": "敏感段落先遮住，点一下可查看。Bot 对话隐藏所有标注行。",
  "Hide labelled passages": "隐藏标注内容", "Passages hidden": "已隐藏标注",
  "Personal and sensitive passages are hidden. Notebook sections stay visible.": "隐藏私人和敏感段落，笔记分类仍可见。",
  "Hides labelled passages and closes private notebook sections for screen sharing.": "隐藏标注段落并关闭私人分类，适合共享屏幕。",
  "Sensitive · tap to show": "敏感 · 点一下显示", "Cover again": "重新遮住", "A sensitive item (covered)": "一件敏感的事（已遮住，在「显示」里选全部显示可看）", "Sensitive": "敏感", "Personal passage": "私人", "All": "全部", "Covered": "遮敏感", "Public": "公开", "Display": "显示", "Language": "语言", "1 passage hidden": "1 处已隐藏", "{n} passages hidden": "{n} 处已隐藏",
  "Not shown at Public only": "只看公开时不显示", "This page is about your own people, work or machines, and nothing on it is marked public.": "这一页讲的是你自己的人、事或机器，上面没有标成公开的内容。",
  "{n} waiting on you": "{n} 件等你处理", "{n} open items": "{n} 件待处理", "{n} people": "{n} 位人物", "{n} keys": "{n} 把钥匙", "{n} devices": "{n} 台设备", "{n} sessions": "{n} 个会话", "{n} questions": "{n} 个问题",
  "1 changed page is in a section that is closed at Public only.": "另有 1 页改动在只看公开时关闭的栏目里。", "{n} changed pages are in sections that are closed at Public only.": "另有 {n} 页改动在只看公开时关闭的栏目里。" });
const PRIVACY_WORDS = { all: ["Show all", "Personal and sensitive passages are shown."],
  cover: ["Cover sensitive", "Sensitive passages are covered until tapped. Bot chats hide all labelled lines."],
  passages: ["Hide labelled passages", "Personal and sensitive passages are hidden. Notebook sections stay visible."],
  public: ["Public only", "Hides labelled passages and closes private notebook sections for screen sharing."] };
let privacyLevel = "cover";
let revealedPage = "";
function pageCovered(r) {
  return r?.category !== "bots" && (REM.cover_sets?.[privacyLevel] || []).some(tag => r?.privacy_tags?.includes(tag));
}
// This computer: a file opened here, or the live reader on loopback. The phone and the relay are elsewhere.
function onThisComputer() { return location.protocol === "file:" || /^(127\.0\.0\.1|localhost|\[::1\])$/.test(location.hostname); }
function privacyDefault() { return "cover"; }
function applyPrivacyClasses() {
  const root = document.documentElement;
  root.classList.toggle("hide-private", privacyLevel === "public");
  root.classList.toggle("privacy-cover", privacyLevel === "cover");
}
let privacyRemoved = false;  // whether Public only has taken passages out of the page since it was drawn
// Public only by place (#3586). A labelled passage is the only thing the notebook ever marks, so a place whose rows
// are the owner's own people, open items, keys, machines or sessions has nothing in it that anyone marked public:
// at Public only such a place is closed and says how many things it holds. It closes when Public only was chosen
// (in the menu, the palette, or saved on this device); a remote reader that merely *starts* there keeps its places
// until someone chooses, and a shared snapshot is never closed, since its content was already chosen for its reader.
const PUBLIC_CLOSED = { today: "{n} waiting on you", open: "{n} open items", people: "{n} people", keys: "{n} keys", devices: "{n} devices", sessions: "{n} sessions", reviews: "{n} questions" };
let privacyStarted = false;  // the level is the reader's own starting default, nobody chose it
function publicClosing() { return privacyLevel === "public" && !privacyStarted && !REM?.shared; }
function privacyScope() { return privacyLevel === "public" && !publicClosing() ? "passages" : privacyLevel; }
function privacyLevels() { return REM?.shared ? PRIVACY_LEVELS.filter(level => level !== "public") : PRIVACY_LEVELS; }
// The place a route belongs to when that place is closed at Public only, else "".
function publicClosedPlace({ record, category, query, view, reviews } = {}) {
  if (!publicClosing()) return "";
  if (reviews) return "reviews";  // questions about the owner's people, each with its basis
  if (query) return "";
  const kind = record ? record.split("/")[0] : view === "agenda" ? "agenda" : view === "open" ? "open" : category || (view ? "" : "today");
  const place = kind === "agenda" ? "today" : kind;  // a day's page belongs to the calendar in Today
  return PUBLIC_CLOSED[place] ? place : "";
}
function publicClosedRecord(r) { return publicClosing() && (r?.category === "agenda" || !!PUBLIC_CLOSED[r?.category]); }
function publicClosedCount(place) {
  return place === "reviews" ? (REM.reviews || []).length : place === "today" ? threadCounts().mine : place === "open" ? threadCounts().open : inCategory(place).length;
}
// The changed pages a list leaves out at Public only, as a number.
function closedPagesLine(n) {
  return t(n === 1 ? "1 changed page is in a section that is closed at Public only." : "{n} changed pages are in sections that are closed at Public only.", { n });
}
// What a closed place draws: its name, why, how many, and the one tap back to this computer's level.
function publicGate(place, isRecord) {
  const back = el("button", { type: "button", class: "public-gate-back", "data-action": "secondary", text: t("Cover sensitive") });
  back.onclick = () => setPrivacy("cover");
  const name = place === "today" ? t("Today") : place === "open" ? t("To-do") : place === "reviews" ? t("Questions & connections") : label(place);
  return el("div", { class: "empty public-gate reader-empty", "data-place": place }, [
    el("span", { class: "lead", text: t("Not shown at Public only") + (uiLanguage === "zh" ? "：" : ": ") + name }),
    el("p", { text: t("This page is about your own people, work or machines, and nothing on it is marked public.") }),
    isRecord ? null : el("p", { class: "public-gate-n", text: t(PUBLIC_CLOSED[place], { n: publicClosedCount(place) }) }), back].filter(Boolean));
}
function setPrivacy(level, { save = true, redraw: again = true, started = false } = {}) {
  revealedPage = "";
  const prevLevel = privacyLevel;
  const wasPublic = typeof document !== "undefined" && !!document.documentElement?.classList?.contains("hide-private");
  const closedBefore = publicClosing();
  const scope = PRIVACY_LEVELS.includes(level) ? level : privacyDefault();
  privacyLevel = scope === "passages" ? "public" : scope;
  privacyStarted = scope === "passages" || started;
  applyPrivacyClasses();
  const isPublic = privacyLevel === "public";
  // The source card is outside the page that is drawn again, so one left open would keep the names it was built with.
  if ((publicClosing() !== closedBefore || isPublic !== wasPublic) && typeof closeEvidence === "function") closeEvidence();
  if (save) readerStorage("co-rem-privacy", privacyScope());
  renderPrivacyControl();
  renderDisplayMenu();
  if (!again || !REM) return;
  const botRoute = route().view === "bots" || route().record?.startsWith("bots/") || route().category === "bots";
  const maskChanged = (prevLevel === "all") !== (privacyLevel === "all") && (REM.records || []).some(r => r.private);
  if ((botRoute && prevLevel !== privacyLevel) || (privacyLevel !== "public" && privacyRemoved) || maskChanged || prevLevel !== privacyLevel && isPublic || closedBefore !== publicClosing()) {
    // Passages Public only took out, or private-title masks toggled (#3387, #3436), redraw cleanly from the notebook.
    privacyRemoved = false;
    drawKeepingView(true);
  } else {
    if (privacyLevel !== "cover") uncurtain(document);
    applyPrivacy(document.body);
  }
  document.querySelectorAll(".activity-list").forEach(list => list.refreshActivity?.());
  document.querySelectorAll(".session-find").forEach(bar => bar.refreshSessionFind?.());
  const query = new URLSearchParams(location.hash.slice(1)).get("q");
  if (query) search(query);
  refreshFocusExpansion();
  if (wasPublic !== isPublic && REM.records.some(r => r.private && ["knowledge", ...STATEMENT_CATEGORIES].includes(r.category))) render();
}
function uncurtain(root) {
  for (const node of root.querySelectorAll(".curtain")) {
    frostClear(node);
    node.classList.remove("curtain", "lifted", "curtain-more");
    for (const name of ["role", "aria-label", "aria-hidden", "tabindex", "data-curtain", "title"]) node.removeAttribute(name);
  }
}
// ---------- the frosted cover (#3604) ----------
// A covered passage is drawn as frosted glass, the way a chat app hides a spoiler. A blur over the real words would
// leak them (a selection copies them, the browser's find lands on them, a screen reader reads them, a screenshot can
// be sharpened), so what is blurred is a stand-in: the same elements, each letter swapped for another of its kind,
// spaces and punctuation where they were, so the passage keeps its length and its line breaks. The passage's own
// nodes are held here, out of the document, until the cover is cleared.
const FROST_KEPT = new WeakMap();
const FROST_HAN = "的一是在不了有和人这中大为上个国我以要他时来用们生到作地于出就分对成会可主发年动同工也能下过子说产种面而方后多定行学法所民得经";
const FROST_BLANK = new Set(["IMG", "SVG", "VIDEO", "AUDIO", "IFRAME", "CANVAS", "OBJECT", "EMBED", "INPUT", "TEXTAREA", "SELECT", "SCRIPT", "STYLE"]);
const FROST_INLINE = new Set(["SPAN", "A", "EM", "STRONG", "B", "I", "U", "S", "CODE", "MARK", "SMALL", "Q", "CITE", "ABBR", "TIME", "SUB", "SUP", "LABEL", "BUTTON"]);
// A letter is swapped for another about as wide (a narrow one for a narrow one), so the stand-in wraps where the
// passage does and clearing it does not move the page.
const FROST_SETS = ["iljtfr", "mw", "abcdeghknopqsuvxyz", "IJ", "MW", "ABCDEFGHKLNOPQRSTUVXYZ"];
function frostGlyph(ch, n) {
  if (/[0-9]/.test(ch)) return String(n % 10);
  const set = FROST_SETS.find(letters => letters.includes(ch));
  if (set) return set[n % set.length];
  if (/\p{Script=Han}/u.test(ch)) return FROST_HAN[n % FROST_HAN.length];
  return /[\p{L}\p{N}]/u.test(ch) ? FROST_SETS[2][n % FROST_SETS[2].length] : ch;   // a space or a mark keeps the line's shape
}
// The same passage always draws the same stand-in (seeded by its length), so a redraw does not flicker.
function frostStandIn(from, state) {
  const out = document.createDocumentFragment();
  for (const child of from.childNodes) {
    if (child.nodeType === Node.TEXT_NODE) {
      out.append([...child.nodeValue].map(ch => frostGlyph(ch, (state.n = (state.n * 1103515245 + 12345) & 0x7fffffff) >>> 8)).join(""));
    } else if (child.nodeType === Node.ELEMENT_NODE && !child.classList.contains("frost-again")) {
      // Only the class comes along: an href, a title, an id or a data- attribute could carry the words.
      const copy = document.createElement(FROST_BLANK.has(child.tagName.toUpperCase()) || ["A", "BUTTON", "LABEL"].includes(child.tagName) ? "span" : child.tagName);
      if (typeof child.className === "string" && child.className) copy.className = child.className;
      if (!FROST_BLANK.has(child.tagName.toUpperCase())) copy.append(frostStandIn(child, state));
      out.append(copy);
    }
  }
  return out;
}
function frostDrawn(node) { return node.childNodes.length === 1 && node.firstChild.classList?.contains("frost") && FROST_KEPT.has(node); }
function frostCover(node) {
  if (frostDrawn(node)) return;
  node.querySelectorAll(":scope > .frost, .frost-again").forEach(old => old.remove());   // words written in over a cover: cover those
  const kept = document.createDocumentFragment(), state = { n: (node.textContent.length * 2654435761) >>> 0 };
  const shown = el("span", { class: "frost" + (FROST_INLINE.has(node.tagName) ? "" : " frost-block"), "aria-hidden": "true" });
  shown.inert = true;
  shown.append(frostStandIn(node, state));
  kept.append(...node.childNodes);
  FROST_KEPT.set(node, kept);
  node.append(shown);
}
function frostClear(node) {
  const kept = FROST_KEPT.get(node);
  FROST_KEPT.delete(node);
  node.querySelectorAll(":scope > .frost, .frost-again").forEach(old => old.remove());
  if (kept) node.append(kept);
}
// Covered: the first passage of a row is the control (one tab stop, one name), the others are drawn with it.
function coverCurtain(node, first = true) {
  node.classList.add("curtain");
  node.classList.remove("lifted");
  node.classList.toggle("curtain-more", !first);
  node.setAttribute("data-curtain", t("Sensitive · tap to show"));
  node.title = t("Sensitive · tap to show");
  if (first) {
    node.tabIndex = 0;
    node.setAttribute("role", "button");
    node.setAttribute("aria-label", t("Sensitive · tap to show"));
    node.removeAttribute("aria-hidden");
  } else {
    for (const name of ["role", "aria-label", "tabindex"]) node.removeAttribute(name);
    node.setAttribute("aria-hidden", "true");
  }
  frostCover(node);
}
// The old switch and every "Show labelled passages" button now go through the levels.
// It only ever took passages in and out, so it does not close a place (#3586): that is the menu's 只看公开.
function togglePrivate() { setPrivacy(document.documentElement.classList.contains("hide-private") ? "all" : "passages"); }
function revealLabelled() { setPrivacy("all"); }
function renderPrivacyControl() {
  const button = document.getElementById("privacy-level");
  if (!button) return;
  const [word, description] = PRIVACY_WORDS[privacyScope()];
  button.replaceChildren(el("span", { class: "pl-short", text: t(word) }));
  button.title = t(description);
  button.setAttribute("aria-label", t("Privacy") + ": " + t(word));
  button.onclick = event => { event.stopPropagation(); togglePrivacyMenu(); };
}
function privacyMenuItems(close, opener) {
  return privacyLevels().map(level => {
    const [word, description] = PRIVACY_WORDS[level];
    const item = el("button", { type: "button", role: "menuitemradio", "aria-checked": String(level === privacyScope()), "data-level": level },
      [el("span", { text: t(word) }), el("small", { text: t(description) })]);
    item.onclick = () => {
      close(false);
      if (level === "cover") forgetLifts();
      setPrivacy(level);
      opener.focus({ preventScroll: true });
    };
    return item;
  });
}
function togglePrivacyMenu(open) {
  const button = document.getElementById("privacy-level"), host = button.parentElement;
  const shown = host.querySelector(".privacy-menu");
  if (shown || open === false) { shown?.remove(); button.setAttribute("aria-expanded", "false"); return; }
  const menu = el("ul", { class: "privacy-menu", role: "menu", "aria-label": t("Privacy") }, [
    ...privacyMenuItems(togglePrivacyMenu, button).map(item => el("li", {}, [item])),
    el("li", { class: "privacy-legend", role: "presentation" }, [
      el("span", {}, [el("i", { class: "personal", "aria-hidden": "true" }), t("Personal passage")]),
      el("span", {}, [el("i", { class: "sensitive", "aria-hidden": "true" }), t("Sensitive")])
    ])
  ]);
  host.appendChild(menu);
  button.setAttribute("aria-expanded", "true");
  menu.querySelector('[aria-checked="true"]').focus({ preventScroll: true });
}
// A labelled passage: one the markdown marked [personal] or [sensitive]. Raw source excerpts and conversation
// messages are .private too, but carry no label; they keep their own rule (hidden at Public only by CSS).
function labelled(node) { return node.hasAttribute("data-level") || !!node.querySelector(".privacy-tag, [data-level]"); }
// A labelled passage's level: its own data-level, else the strongest label inside it.
function passageLevel(node) {
  return node.dataset.level || (node.querySelector('[data-level="sensitive"], .privacy-tag.sensitive') ? "sensitive" : "personal");
}
// Applied to whatever the page draws (a MutationObserver below), so every place gets it: pages, cards, sheets,
// search, side cards, tag pages.
// The net under every place that draws page words as plain text, a title or an aria-label without going through
// inline() (a relation reason was one, #3425): a raw [personal]/[sensitive] mark is a label, never a word, so it is
// taken out at every level, and the element that held it becomes a passage at that level, which the rules below then
// curtain (遮敏感) or remove (只看公开). A title or aria-label that held one is dropped below 全部显示.
const RAW_MARK = /[ \t]*[\[［]#?(personal|sensitive|private)[\]］]/gi;
function sweepRawMarks(root) {
  const txt = root.textContent || "";
  const hasBracketText = txt.includes("[") || txt.includes("［");
  if (hasBracketText) {
    const marked = [];
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      // A session quote is the owner's own typing, kept literally, a typed "[personal]" included (test_rem_sessions).
      if (!/[\[［]#?(?:personal|sensitive|private)[\]］]/i.test(node.nodeValue) || node.parentElement?.closest("textarea, input, code, pre, script, style, .session-quote")) continue;
      marked.push(node);
    }
    for (const node of marked) {
      const level = /[\[［]#?sensitive[\]］]/i.test(node.nodeValue) ? "sensitive" : "personal";
      node.nodeValue = node.nodeValue.replace(RAW_MARK, "");
      const host = node.parentElement;
      if (host && !host.closest("[data-level]")) { host.classList.add("private"); host.dataset.level = level; }
    }
  }
  const attrSel = '[title*="["], [title*="［"], [aria-label*="["], [aria-label*="［"]';
  for (const el of [...(root.matches?.(attrSel) ? [root] : []), ...(root.querySelectorAll ? root.querySelectorAll(attrSel) : [])]) {
    for (const name of ["title", "aria-label"]) {
      const value = el.getAttribute(name);
      if (!value || !/[\[［]#?(?:personal|sensitive|private)[\]］]/i.test(value)) continue;
      if (privacyLevel === "all") el.setAttribute(name, value.replace(RAW_MARK, "")); else el.removeAttribute(name);
    }
  }
}
function applyPrivacy(root) {
  if (!(root instanceof Element)) return;
  sweepRawMarks(root);
  if (privacyLevel === "all") return;
  const within = selector => [...(root.matches(selector) ? [root] : []), ...root.querySelectorAll(selector)];
  if (privacyLevel === "cover") {
    for (const node of within(".private")) {
      if (!labelled(node) || node.closest(".curtain") || node.parentElement?.closest(".private")) continue;
      node.dataset.level = passageLevel(node);
      if (!(REM.cover_sets?.cover || ["sensitive"]).includes(node.dataset.level)) continue;
      coverCurtain(node);
    }
    // One item is one cover (#3586): the covered passages of a row are one control. Each stays frosted in its own
    // place (#3604: the sentence keeps its length), the first is the tab stop and carries the name, and clearing one
    // clears them all. Regrouped whenever the row or a part of it arrives, since a part may be covered before it
    // is in its row.
    const rows = new Set([...within(".curtain:not(.lifted)").map(curtainRow), root.closest("li, tr")].filter(Boolean));
    for (const row of rows) {
      const bars = [...row.querySelectorAll(".curtain:not(.lifted)")].filter(other => curtainRow(other) === row);
      bars.forEach((bar, i) => { if (bar.classList.contains("curtain-more") !== i > 0 || !frostDrawn(bar)) coverCurtain(bar, i === 0); });
    }
    for (const node of within(".curtain:not(.lifted)")) if (liftedRows.has(curtainKey(node))) liftCurtain(node, { remember: false });
    return;
  }
  // Public only: the passages leave the page, and each place says how many it lost.
  const lost = new Map();
  for (const node of within(".private, li.private-item, .private-entry, .privacy-only > .privacy-content")) {
    if (!node.isConnected && node !== root) continue;
    if (node.classList.contains("private") && !labelled(node)) continue;
    const quiet = node.closest(".privacy-only") || node.classList.contains("private-entry");
    const place = node.parentElement?.closest(".deep-note, .entry, .qcard, .pcard, dialog, #main");
    if (place && !quiet) lost.set(place, (lost.get(place) || 0) + 1);
    if (node === root) { node.replaceChildren(); node.hidden = true; } else mendAfterRemoving(node);
    privacyRemoved = true;
  }
  pruneEmptyPublicSections(root);
  for (const [place, n] of lost) {
    if (!place.isConnected && place !== root) continue;
    if (place.matches("li, td")) continue;  // a row's own gap says it; a line per row would be noise
    const line = place.querySelector(":scope > .privacy-count") || place.appendChild(el("p", { class: "privacy-count" }));
    const total = Number(line.dataset.n || 0) + n;
    line.dataset.n = total;
    line.textContent = t(total === 1 ? "1 passage hidden" : "{n} passages hidden", { n: total });
  }
}
// #3417: At Public only, any container or section whose ONLY content was private vanishes completely — heading included.
function pruneEmptyPublicSections(root) {
  if (!(root instanceof Element) || typeof document === "undefined") return;
  const within = selector => [...(root.matches(selector) ? [root] : []), ...root.querySelectorAll(selector)];
  function removeHeadingLinks(id) {
    if (!id) return;
    const suffix = "&h=" + encodeURIComponent(id);
    for (const link of document.querySelectorAll(".toc a, .jump a")) {
      if (!link.getAttribute("href")?.endsWith(suffix)) continue;
      const jump = link.closest(".jump");
      link.closest("li")?.remove();
      if (jump) refreshJumpSummary(jump);
    }
  }
  const emptyText = node => {
    const clone = node.cloneNode(true);
    clone.querySelectorAll(".heading-anchor, .privacy-count, .private-history-notice, .private-hidden-notice").forEach(n => n.remove());
    return !/[\p{L}\p{N}]/u.test(clone.textContent || "");
  };
  for (const list of within("ul, ol, dl, p, blockquote")) {
    if (!list.isConnected || list.matches(".privacy-menu, .toc, [role='status'], [role='alert'], [aria-live]")) continue;
    if (list.matches("ul, ol, dl") && ![...list.children].some(c => !c.hidden && !emptyText(c))) { list.remove(); privacyRemoved = true; }
    else if (list.matches("p, blockquote") && !list.classList.contains("privacy-count") && emptyText(list) && !list.querySelector("img, svg, input, button")) { list.remove(); privacyRemoved = true; }
  }
  for (const block of within(".block-insight, .block-threads, .block-history, .block-standing, .person-threads, .focus-facts, .relation-list, .document-list")) {
    if (block.isConnected && emptyText(block)) { block.remove(); privacyRemoved = true; }
  }
  // Flat headings in .note (h2 followed by siblings until next h2): remove h3s first, then h2s with no public content after them.
  for (const level of ["H3", "H2"]) {
    for (const h of within(level.toLowerCase())) {
      if (!h.isConnected || !h.parentElement?.matches(".note, .entry-text")) continue;
      let cur = h.nextElementSibling, hasContent = false;
      while (cur && cur.tagName !== "H2" && !(level === "H3" && cur.tagName === "H3")) {
        if (!cur.hidden && !cur.classList.contains("privacy-count") && !emptyText(cur)) { hasContent = true; break; }
        cur = cur.nextElementSibling;
      }
      if (!hasContent) {
        removeHeadingLinks(h.id);
        h.remove();
        privacyRemoved = true;
      }
    }
  }
  for (const sec of within(".focus-next, .project-decided, .entry-sec, .focus-section, .widget:not(.others):not(.tnext), .ov-page section:not(.ov-stage)")) {
    if (!sec.isConnected) continue;
    const clone = sec.cloneNode(true);
    clone.querySelectorAll("h1, h2, h3, h4, .focus-next > .k, .wt, .activity-head, .activity-filters, .activity-more, .relation-description, .privacy-count, .private-history-notice, .private-hidden-notice").forEach(n => n.remove());
    if (!/[\p{L}\p{N}]/u.test(clone.textContent || "")) {
      const id = sec.id || sec.querySelector("h2[id], h3[id]")?.id;
      removeHeadingLinks(id);
      sec.remove();
      privacyRemoved = true;
    }
  }
}
// A passage taken out of a sentence leaves the text either side to read on: the space before the punctuation that
// followed it goes, and an English sentence it opened starts with a capital ("classes. it will close", rc36).
function mendAfterRemoving(node) {
  const before = node.previousSibling, after = node.nextSibling;
  node.remove();
  if (after?.nodeType !== Node.TEXT_NODE) return;
  const opened = !before || (before.nodeType === Node.TEXT_NODE && /(^|[.!?]["”’')]?)\s*$/.test(before.nodeValue));
  if (opened) after.nodeValue = after.nodeValue.replace(/^(\s*)([a-z])/, (m, gap, letter) => gap + letter.toUpperCase());
  if (before?.nodeType === Node.TEXT_NODE && /^\s*[.,;:!?。，；：！？]/.test(after.nodeValue)) {
    before.nodeValue = before.nodeValue.trimEnd();
    after.nodeValue = after.nodeValue.trimStart();
  }
}
// The row a curtain belongs to: one list item, one table row. Prose outside a list has none, each passage its own bar.
function curtainRow(node) { return node.parentElement?.closest("li, tr"); }
// A row the owner uncovered stays uncovered on this device (#3536): he read it once and should not have to tap
// it every morning. The key is a hash of the row's own words, so nothing about the row is written down, and a
// row whose words change is covered again. Choosing 遮住敏感 from the menu covers everything and forgets them.
const LIFTED_KEY = "co-rem-lifted", LIFTED_MAX = 300;
let liftedRows = (() => { try { return new Set(JSON.parse(localStorage.getItem(LIFTED_KEY) || "[]")); } catch (error) { return new Set(); } })();
function curtainKey(node) {
  // The row's own words, covered or not (#3604): a covered passage draws a stand-in, so its words are read from
  // where they are kept.
  const row = curtainRow(node) || node;
  let said = row.textContent;
  for (const one of [row, ...row.querySelectorAll(".curtain")]) {
    const kept = FROST_KEPT.get(one);
    if (kept) said = said.replace(one.textContent, () => kept.textContent);
  }
  const words = said.replace(/\s+/g, " ").trim();
  let hash = 5381;
  for (let i = 0; i < words.length; i++) hash = (hash * 33 ^ words.charCodeAt(i)) >>> 0;
  return hash.toString(36) + "." + words.length;
}
function rememberLift(node) {
  liftedRows.delete(curtainKey(node));
  liftedRows.add(curtainKey(node));
  liftedRows = new Set([...liftedRows].slice(-LIFTED_MAX));
  readerStorage(LIFTED_KEY, JSON.stringify([...liftedRows]));
}
function forgetLifts() {
  liftedRows = new Set();
  readerStorage(LIFTED_KEY, "[]");
  if (typeof document !== "undefined") uncurtain(document);  // so the level, applied next, covers them again
}
function curtainGroup(node) {
  const row = curtainRow(node);
  return row ? [...row.querySelectorAll(".curtain")].filter(other => curtainRow(other) === row) : [node, ...node.querySelectorAll(".curtain")];
}
function liftCurtain(node, { remember = true } = {}) {
  if (remember) rememberLift(node);
  // A passage covered inside another (a part covered before it was put in its row) is out of the page until the
  // outer one is cleared, so the group is read again after each pass until nothing in it is covered.
  const group = [], covered = () => curtainGroup(node).filter(one => !one.classList.contains("lifted"));
  for (let pass = covered(); pass.length; pass = covered()) {
    for (const one of pass) {
      frostClear(one);
      one.classList.add("lifted");
      one.classList.remove("curtain-more");
      for (const name of ["role", "aria-label", "aria-hidden", "tabindex", "title"]) one.removeAttribute(name);
      group.push(one);
    }
  }
  // Cleared is not for good: one small control after the row's last passage covers it again.
  const again = el("button", { type: "button", class: "frost-again", "aria-label": t("Cover again"), title: t("Cover again") });
  again.onclick = event => {
    event.preventDefault(); event.stopPropagation();
    again.remove();
    liftedRows.delete(curtainKey(node));   // covered again on purpose: no longer remembered as read (#3536)
    readerStorage(LIFTED_KEY, JSON.stringify([...liftedRows]));
    let first = null;
    for (const one of group) if (one.isConnected) { coverCurtain(one, !first); first = first || one; }   // an inner one leaves with its outer
    first?.focus();
  };
  again.append(orgIcon("lock"));
  group[group.length - 1].append(again);
}


function redrawMountedGraph() {
  if (typeof graphDraw !== "function" || !document.querySelector(".gx-map")) return;
  if (graphState?.fg) {
    const paper = getComputedStyle(document.documentElement).getPropertyValue("--paper").trim();
    if (paper) graphState.fg.backgroundColor(paper);
    if (typeof graph3dPaint === "function") graph3dPaint();
  }
  graphDraw();
}
function setTheme(mode) {
  if (mode === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = mode;
  readerStorage("co-rem-theme", mode);
  renderRail(railActive());
  redrawMountedGraph();
}
const REM_SKINS = [["porcelain", "Porcelain"], ["klein", "Klein"], ["onion", "Onion"], ["classic", "Classic"]];
function setSkin(skin) {
  const valid = REM_SKINS.some(([k]) => k === skin) ? skin : "porcelain";
  if (valid === "porcelain") delete document.documentElement.dataset.skin;
  else document.documentElement.dataset.skin = valid;
  readerStorage("co-rem-skin", valid);
  if (document.querySelector(".place-principles")) render();
  renderSettings();
  redrawMountedGraph();
}
readerStorage("co-rem-skin").then(saved => {
  if (saved && REM_SKINS.some(([k]) => k === saved) && saved !== "porcelain") {
    document.documentElement.dataset.skin = saved;
    if (document.querySelector(".place-principles")) render();
    if (document.getElementById("foot")?.childElementCount) renderSettings();
  }
});
Object.assign(UI.zh, {
  "Skin": "皮肤", "Porcelain": "冷瓷青翠", "Klein": "克莱因蓝", "Onion": "洋葱书系", "Classic": "经典黑白",
  "Porcelain skin": "冷瓷青翠皮肤", "Klein skin": "克莱因蓝皮肤", "Onion skin": "洋葱书系皮肤", "Classic skin": "经典黑白皮肤",
  "{skin} design guide": "{skin}设计规范", "Skin design guide": "皮肤设计规范", "Choose a skin": "选择皮肤",
  "Appearance": "外观", "Selected": "已选", "Back to Settings": "返回设置"
});

// ---------- helpers ----------
function esc(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
function el(tag, attrs, children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "text") node.textContent = v;
    else if (k === "html") node.innerHTML = v;
    else if (v === true) node.setAttribute(k, "");
    else node.setAttribute(k, v);
  }
  // A child may itself be a list (a map of cells, a group of spans): flatten it here rather than making every caller
  // remember, and leave out the falsy slots a conditional leaves behind. Handing appendChild a non-Node throws, and a
  // throw mid-draw used to blank #main (2026-11-30).
  for (const child of (children || []).flat(Infinity)) {
    if (child == null || child === false) continue;
    node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
  }
  return node;
}
const CATEGORY_LABEL = {
  people: "People", orgs: "Organisations", agents: "Agents", devices: "Devices", bots: "Bots", projects: "Projects", skills: "Skills", knowledge: "Knowledge", keys: "Keys",
  opportunities: "Opportunities", decisions: "Decisions", principles: "Principles", works: "Works",
  agenda: "Agenda", sessions: "Agent sessions", notes: "AI notes", logs: "Maps"
};
// notes/ and logs/ are what co rem wrote about its own work: read under Activity, not counted as memory.
const ACTIVITY = new Set(["notes", "logs"]);
function memoryCategories() { return REM.categories.filter(c => !ACTIVITY.has(c)); }
// A skill's run report is opened from its skill page, never listed on its own.
function skillReport(r) { return r.path.startsWith("logs/skill-runs-"); }
function categoryHref(c) { return ACTIVITY.has(c) ? "#view=activity" : "#c=" + c; }
function categoryName(c) { return ACTIVITY.has(c) ? t("Activity") : label(c); }
function label(c) { return t(CATEGORY_LABEL[c] || c); }
function singular(c) { return t(({ people: "Person", orgs: "Organisation", agents: "Agent", devices: "Device", bots: "Bot", skills: "Skill", projects: "Project", decisions: "Decision", principles: "Principle" })[c] || CATEGORY_LABEL[c]?.replace(/s$/, "") || c); }
const BY_PATH = true;
function byPath(path) { const recs = REM?.records || [], c = byPath._c; if (!c || c[0] !== recs || c[1] !== recs.length) byPath._c = [recs, recs.length, new Map(recs.map(r => [r.path, r]))]; return byPath._c[2].get(path); }
// Services still on a people page (census.py) are left off like held pages (#2008).
function privateTopicHidden(r) { if (r?.privacy_tags) return privacyLevel === "public" && pageCovered(r); return r.private && ["knowledge", ...STATEMENT_CATEGORIES].includes(r.category) && document.documentElement.classList.contains("hide-private"); }
function listRecord(r) {
  if (!pageCovered(r)) return r;
  return {path: r.path, category: r.category, title: privateMaskLabel(r), text: "", tags: r.tags,
    private: true, privacy_tags: r.privacy_tags, written: r.written, updated: r.updated};
}
function listedRecords() { const recs = REM.records || [], hide = typeof document !== "undefined" && !!document.documentElement?.classList?.contains("hide-private"), c = listedRecords._c; if (c && c[0] === recs && c[1] === recs.length && c[2] === hide) return c[3]; const all = recs.filter(r => !privateTopicHidden(r) && !r.catalog_parent && !r.needs_review && !r.unnamed && !r.service && !ACTIVITY.has(r.category) && r.path !== "skills/catalog/index.md").map(r => r.privacy_tags?.length ? listRecord(r) : r), byCat = new Map(); for (const r of all) if (r.category !== "people" || r.path !== REM.owner) (byCat.get(r.category) || byCat.set(r.category, []).get(r.category)).push(r); listedRecords._c = [recs, recs.length, hide, all, byCat]; return all; }
function inCategory(category) { listedRecords(); return listedRecords._c[4].get(category) || []; }
// People known and organisations with a page (#3538): every surface that shows either total reads it here, so People,
// Organisations, Today and the graph never give one thing two numbers. It is census.people_pages / orgs_with_page
// (REM.totals) read off the listed pages, not the payload, so marking someone 不是人 moves the total with the list at
// once; test_rem_one_count_browser pins the two equal.
function notebookTotal(kind) { return inCategory(kind).length; }
// A list shows what the address's tag filter keeps (#3093): the list views read their rows through this.
function listRows(category) {
  const { tag, category: shown, record, query } = route();
  const all = inCategory(category);
  // WeChat and Mail are tags (#3687), so 来源 is this same filter.
  return tag && shown === category && !record && !query && TAG_LISTS.includes(category) ? tagged(all, tag) : all;
}
// WeChat beside mail on People (#3346, #3347): when the owner last talked with someone on WeChat, and whether a page
// is an address-book friend with nothing to read yet. The night's map keeps both (onboard.activity / onboard.idle).
function chatActivity(r) { return (REM.chat_activity || {})[r.path] || null; }
function restingFriends() { return REM._resting || (REM._resting = new Set(REM.idle_people || [])); }
function wechatPage(r) { return !!chatActivity(r) || restingFriends().has(r.path); }
function personSources(r) {
  return [recordEmails(r).length || r.mail?.mails ? "mail" : "", wechatPage(r) ? "wechat" : ""].filter(Boolean);
}
const isoDay = value => (String(value || "").match(/\d{4}-\d{2}-\d{2}/) || [""])[0];
// A WeChat-only friend the owner has not talked with in 90 days: People keeps the table for recent contact.
function quietFriend(r) {
  const chat = chatActivity(r);
  if (!chat || personSources(r).includes("mail")) return false;
  const asOf = REM.as_of || "";
  if (REM._quiet?.asOf !== asOf) REM._quiet = { asOf, cutoff: calendarDay(new Date(Date.parse(asOf || new Date().toISOString()) - 90 * 864e5).toISOString()) };
  return calendarDay(chat.last) < REM._quiet.cutoff;
}
function peopleExclusions() {
  const people = REM.records.filter(r => r.category === "people");
  return { held: people.filter(r => r.needs_review).length,
    service: people.filter(r => r.service && !r.needs_review).length };
}
// The default notebook needs no --root; another shows `~/` for home, which only expands unquoted.
function href(r) { return r.path?.startsWith("tag:") ? tagHref(r.path.slice(4)) : "#r=" + encodeURIComponent(r.path); }

// The hash remains the shareable address. The native entries on either side of a
// directory → record navigation own the transient list view and its return link.
let renderedHash, restoringList, recordScroll;

function directoryTitle({ record, category, query, reviews, view }) {
  if (query) return "Search";
  if (reviews) return "Questions & connections";
  if (record || knowledgeShowsGraph({ category, view }) || category === "agenda") return "";
  if (view === "activity" || ACTIVITY.has(category)) return "Activity";
  if (view === "changes") return "Memory changes";
  return CATEGORY_LABEL[category] || "";
}

// Components opt in with just their browsing controls. Form values (including
// drafts and key-entry fields) never become part of navigation history.
function listControl(node, name, read) {
  node.dataset.listControl = name;
  node.readListControl = read;
  return restoringList?.controls[name];
}

function listPosition(opener, openerGroup) {
  const main = document.getElementById("main");
  const controls = [...main.querySelectorAll("[data-list-control]")];
  return { hash: location.hash, y: scrollY, opener, openerGroup, privacy: privacyLevel,
    controls: Object.fromEntries(controls.map(node => [node.dataset.listControl, node.readListControl()])),
    panes: [...main.querySelectorAll(".sheet-scroll, .directory-scroll, .friend-list")].map(node => [node.scrollLeft, node.scrollTop]),
    open: [...main.querySelectorAll("details[open]")].map(detailsKey),
    revealedSessions: [...new Set([...main.querySelectorAll("[data-revealed-session]")].map(node => node.dataset.revealedSession))] };
}

function beginListRender(hash, state) {
  const entering = renderedHash !== hash;
  recordScroll = !entering && state.record ? scrollY : undefined;
  const saved = entering ? history.state?.remList : null;
  restoringList = saved?.hash === hash && saved.privacy === privacyLevel ? saved : null;
  if (!entering && directoryTitle(state)) restoringList = listPosition();
  if (entering && renderedHash !== undefined && !restoringList && hash !== "#today-calendar") window.scrollTo(0, 0);
  renderedHash = hash;
}

function finishListRender() {
  const back = history.state?.remBack;
  if (back) for (const link of document.querySelectorAll("a[data-list-back]")) {
    link.setAttribute("href", back.hash);
    link.textContent = link.dataset.listBack + t(back.title);
  }
  if (recordScroll !== undefined && recordScroll !== scrollY) window.scrollTo(0, recordScroll);
  const saved = restoringList;
  restoringList = null;
  if (!saved) return;
  restoreView(saved);
  document.querySelectorAll("#main :is(.sheet-scroll, .directory-scroll, .friend-list)").forEach((node, i) => {
    if (saved.panes[i]) node.scrollTo(...saved.panes[i]);
  });
  if (saved.opener) {
    const group = document.getElementById(saved.openerGroup) || document.getElementById("main");
    const links = group.querySelectorAll("a[href=" + CSS.escape(saved.opener) + "]");
    [...links].find(link => !link.closest("details:not([open])") && link.getClientRects().length)?.focus({ preventScroll: true });
  }
}

function openListRecord(hash, neighbour = false, openerGroup) {
  const state = route(), title = directoryTitle(state);
  let back = history.state?.remBack;
  if (title) {
    history.replaceState({ ...history.state, remList: listPosition(hash, openerGroup) }, "");
    back = { hash: location.hash, title, steps: 1 };
  } else if (back && (neighbour || new URLSearchParams(hash.slice(1)).get("r") === state.record)) {
    back = { ...back, steps: back.steps + 1 };
  } else return false;
  location.hash = hash;
  history.replaceState({ ...history.state, remBack: back }, "");
  return true;
}

function plainLinkClick(event) {
  return !event.defaultPrevented && !event.button && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey;
}

function followListLink(event) {
  if (!plainLinkClick(event)) return;
  const back = history.state?.remBack;
  if (back && event.target.closest?.("a[data-list-back]")) {
    event.preventDefault();
    history.go(-back.steps);
    return;
  }
  const link = event.target.closest?.('#main a[href^="#r="]');
  if (!link || link.target || link.hasAttribute("download") || link.matches(".cite") || link.hash === location.hash) return;
  if (openListRecord(link.hash, !!link.closest(".session-neighbours"), link.closest("details[id]")?.id)) event.preventDefault();
}

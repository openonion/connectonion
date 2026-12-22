// chrome.tabGroups exists only inside an extension; co calls these two
// functions from its driver. There is no content script, no host permission
// and no web-accessible file, so a website cannot see that this is installed.

// Puts the tab whose address is `marker` in the group, making the group when
// `groupId` is null or gone. Returns {tabId, groupId}.
globalThis.coGroupTab = async ({marker, groupId, title, color}) => {
  const tab = (await chrome.tabs.query({})).find(t => (t.pendingUrl || t.url) === marker);
  if (!tab) return null;
  const open = groupId != null && await chrome.tabGroups.get(groupId).catch(() => null);
  const group = await chrome.tabs.group(open ? {tabIds: tab.id, groupId} : {tabIds: tab.id});
  if (!open) await chrome.tabGroups.update(group, {title, color});
  return {tabId: tab.id, groupId: group};
};

// The pages a site opened from this tab, and the pages those opened. They sit
// in the same group and nobody else will close them.
globalThis.coCloseChildren = async ({tabId}) => {
  const tabs = await chrome.tabs.query({});
  const closing = new Set([tabId]);
  for (let grew = true; grew;) {
    grew = false;
    for (const tab of tabs) {
      if (!closing.has(tab.id) && closing.has(tab.openerTabId)) {
        closing.add(tab.id);
        grew = true;
      }
    }
  }
  closing.delete(tabId);
  await chrome.tabs.remove([...closing]);
  return closing.size;
};

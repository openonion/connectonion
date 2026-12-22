// chrome.tabGroups exists only inside an extension; co calls this
// function from its driver. There is no content script, no host permission
// and no web-accessible file, so a website cannot see that this is installed.

// Puts the tab whose address is `marker` in the group, making the group when
// `groupId` is null or gone. Returns the group id.
globalThis.coGroupTab = async ({marker, groupId, title, color}) => {
  const tab = (await chrome.tabs.query({})).find(t => (t.pendingUrl || t.url) === marker);
  if (!tab) return null;
  const open = groupId != null && await chrome.tabGroups.get(groupId).catch(() => null);
  const group = await chrome.tabs.group(open ? {tabIds: tab.id, groupId} : {tabIds: tab.id});
  if (!open) await chrome.tabGroups.update(group, {title, color});
  return group;
};

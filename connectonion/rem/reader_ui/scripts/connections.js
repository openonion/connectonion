function connectionSummary() {
  if (REM.shared || !REM.connections) return null;
  const active = REM.connections.filter(row => row.state !== "Not connected");
  const label = active.map(row => t(row.name) + " " + (["Expired", "Stale", "Read failed"].includes(row.state) ? "⚠" : "✓")).join(" · ");
  const link = el("a", { class: "set-row connection-summary", href: "#view=connections" }, [
    el("span", { class: "set-k", text: t("Connections") }), el("span", { class: "set-note", text: label || t("No services connected") }), icon("right")]);
  link.onclick = () => { document.getElementById("settings").close(); closeNav(); };
  return link;
}

function connectionTasks() {
  const rows = REM.shared ? [] : REM.connections || [];
  return rows.filter(row => row.task).map(row => ({
    title: t(row.task, { service: t(row.name) }), group: row.setup, row: row.setup ? null : row
  }));
}

function connectionAction(row, label, settings = false) {
  if (!settings && !liveHere())
    return el("span", { class: "set-note", text: t("Use the live reader to fix this.") });
  if (row.fix === "session_import" && liveHere()) {
    const button = el("button", { type: "button", class: "link-btn source-quiet-fix", text: t("Sync now") });
    button.onclick = async () => {
      button.disabled = true;
      button.textContent = t("Syncing…");
      const reply = await hostPost("/rem/source-fix", { fix: row.fix, source: row.source });
      button.disabled = false;
      button.textContent = t(reply.ok && reply.synced ? "Synced" : "Retry sync");
      await refreshConnections();
    };
    return button;
  }
  if (settings && (!row.fix || !liveHere())) return el("code", { class: "source-quiet-command", text: row.command });
  return sourceFixButton(row.fix, label, settings ? row.command : "", row.id);
}

function connectionTaskRow(task) {
  if (!task.row) return el("li", { class: "set-row" }, [
    el("a", { href: "#view=connections&from=" + task.group, text: task.title })]);
  return el("li", { class: "set-row source-quiet-line" }, [el("span", { text: task.title }), connectionAction(task.row, t("Reconnect"))]);
}

function connectionsPage(main) {
  const group = route().from;
  const services = REM.connections || [];
  const filtered = group ? services.filter(row => row.group === group || row.id === group) : [];
  const rows = filtered.length ? filtered : services;
  const back = el("button", { type: "button", class: "link-btn", text: t("Settings") });
  back.onclick = openSettings;
  main.replaceChildren(back, el("h1", { text: t("Connections") }));
  for (const row of rows) {
    const label = row.state === "Not connected" ? "Connect" : "Reconnect";
    const state = row.state !== "Stale" ? t(row.state) : row.fix === "session_import" ? t("Session files waiting for import") : row.since
      ? t("Stale since {date}", { date: row.since }) : t("No new reads for {n} days", { n: row.days });
    main.appendChild(el("div", { class: "set-row connection-service", id: "connection-" + row.id }, [
      el("div", {}, [el("strong", { text: t(row.name) }), el("div", { class: "set-note", text: state })]),
      connectionAction(row, t(label) + " " + t(row.name), true)]));
  }
  if (filtered.length) main.appendChild(el("a", { href: "#view=connections", text: t("All connections") }));
}

let refreshingConnections = false;
async function refreshConnections() {
  if (refreshingConnections || !liveHere() || REM.shared) return;
  refreshingConnections = true;
  const rows = await fetch("/rem/connections").then(reply => reply.ok ? reply.json() : null, () => null)
    .finally(() => { refreshingConnections = false; });
  if (!rows || JSON.stringify(rows) === JSON.stringify(REM.connections)) return;
  REM.connections = rows;
  redrawKeepingScroll();
}

Object.assign(UI.zh, {
  "Session files waiting for import": "有会话文件等待导入", "Sync {service}": "同步 {service}", "Sync now": "立即同步", "Syncing…": "正在同步…", "Synced": "已同步", "Retry sync": "重试同步",
  "Use the live reader to fix this.": "请在实时阅读器中处理。", "{n} need your attention": "{n} 件等你处理", "1 needs your attention": "1 件等你处理",
  "Continue in Terminal": "请在终端中继续", "All connections": "全部连接", "Connections": "连接", "No services connected": "尚未连接服务", "Advanced": "高级", "Connect your mailbox": "连接你的邮箱",
  "Connect a calendar": "连接日历", "Reconnect {service}": "重新连接 {service}", "Connected": "已连接",
  "Not connected": "未连接", "Expired": "授权已失效", "Credentials saved": "已保存凭据", "Source available": "来源可用",
  "Read failed": "读取失败", "Stale since {date}": "自 {date} 起未读到新内容", "No new reads for {n} days": "已有 {n} 天未读到新内容",
  "Connect": "连接", "Reconnect": "重新连接", "WeChat": "微信", "Google Calendar": "Google 日历", "Outlook Calendar": "Outlook 日历"
});

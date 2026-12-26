function connectionSummary() {
  if (REM.shared || !REM.connections) return null;
  const count = states => REM.connections.filter(row => states.includes(row.state)).length;
  const label = [t("{n} verified", {n: REM.connections.filter(row => row.state === "Connected" && row.last_read).length}),
    t("{n} need attention", {n: count(["Expired", "Stale", "Read failed"])}),
    t("{n} available to add", {n: count(["Not connected"])})].join(" · ");
  const link = el("a", { class: "set-row connection-summary", href: "#view=connections" }, [
    el("div", {}, [el("strong", {class: "set-k", text: t("Connections")}), el("div", {class: "set-note", text: label})]), el("strong", {text: t("Add source")}), icon("right")]);
  link.onclick = () => { document.getElementById("settings").close(); closeNav(); };
  return link;
}

function connectionTasks() {
  const rows = REM.shared ? [] : REM.connections || [];
  return rows.filter(row => row.task).map(row => ({
    title: t(row.task, { service: t(row.name) }), group: row.setup, row: row.setup ? null : row,
    mark: "connection:" + (row.setup ? row.setup : row.id)
  })).filter(task => typeof todoMarkClosed !== "function" || !todoMarkClosed(task.mark));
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
  if (row.state === "Connected" && row.last_read) return el("span", {text:""});
  if (settings && (!row.fix || !liveHere())) return el("details", {}, [
    el("summary", {text:t(row.state === "Not connected" ? "Connect on computer" : "Reconnect on computer")}),
    el("code", {class:"source-quiet-command", text:row.command})]);
  return sourceFixButton(row.fix, label, settings ? row.command : "", row.id);
}

function connectionTaskRow(task) {
  const service = task.row, offline = service?.id && !liveHere();
  const title = offline && service.state === "Expired" ? t(service.name) + " · " + t("Expired") : task.title;
  const row = !service ? el("li", { class: "set-row" }, [
    el("a", { href: "#view=connections&from=" + task.group, text: task.title })])
    : el("li", { class: "set-row source-quiet-line" }, [
      el("span", { text: title }),
      offline && service.state === "Expired"
        ? el("a", { class: "connection-detail", href: "#view=connections&from=" + encodeURIComponent(service.id) + "&item=todo", text: t("View connection") })
        : connectionAction(service, t("Reconnect"))]);
  if (typeof dressTodoRow !== "function") return row;
  return dressTodoRow(row, {
    done: false,
    onComplete: () => closeConnectionTask(task, "done"),
    onUndo: () => closeConnectionTask(task, "open"),
    onDelete: () => closeConnectionTask(task, "deleted")
  });
}

function connectionsPage(main) {
  const { from: group, item } = route();
  const services = REM.connections || [];
  const filtered = group ? services.filter(row => row.group === group || row.id === group) : [];
  const rows = filtered.length ? filtered : services;
  const back = item === "todo"
    ? el("a", { class: "link-btn connection-detail", href: "#view=open", text: "‹ " + t("To-do") })
    : el("button", { type: "button", class: "link-btn", text: t("Settings") });
  if (item !== "todo") back.onclick = openSettings;
  main.replaceChildren(back, el("h1", { text: t("Connections") }));
  const section = row => ["Expired", "Stale", "Read failed"].includes(row.state) ? "Needs attention"
    : ["mail", "calendar"].includes(row.group) ? "Mail and calendars"
    : ["codex", "claude-code"].includes(row.id) ? "AI sessions"
    : ["notion", "asana"].includes(row.id) ? "Work apps" : "Messaging";
  for (const name of ["Needs attention", "Mail and calendars", "Messaging", "Work apps", "AI sessions"]) {
    const groupRows = rows.filter(row => section(row) === name);
    if (!groupRows.length) continue;
    main.appendChild(el("h2", {class: "connection-group", text: t(name)}));
    for (const row of groupRows) {
      const label = row.state === "Not connected" ? "Connect" : "Reconnect";
      const state = row.state === "Connected" && !row.last_read ? t("Credentials saved")
        : row.state !== "Stale" ? t(row.state) : row.fix === "session_import" ? t("Session files waiting for import") : row.since
        ? t("Stale since {date}", { date: row.since }) : t("No new reads for {n} days", { n: row.days });
      main.appendChild(el("div", { class: "set-row connection-service", id: "connection-" + row.id }, [
        el("div", {}, [el("strong", { text: t(row.name) }), el("div", { class: "set-note", text: row.last_read ? state + " · " + t("Last read") + " " + row.last_read.slice(0,10) : state })]),
        connectionAction(row, t(label) + " " + t(row.name), true)]));
    }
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
  "{n} connected": "已连接 {n} 项", "{n} need attention": "{n} 项需处理", "{n} available to add": "可添加 {n} 项",
  "Add source": "添加来源", "Mail and calendars": "邮件与日历", "Messaging": "聊天", "AI sessions": "智能体会话", "Work apps": "工作应用",
  "Session files waiting for import": "有会话文件等待导入", "Sync {service}": "同步 {service}", "Sync now": "立即同步", "Syncing…": "正在同步…", "Synced": "已同步", "Retry sync": "重试同步",
  "View connection": "查看连接详情",
  "Connect on computer": "在电脑上连接", "Reconnect on computer": "在电脑上重新连接",
  "Use the live reader to fix this.": "请在实时阅读器中处理。", "{n} need your attention": "{n} 件等你处理", "1 needs your attention": "1 件等你处理",
  "Continue in Terminal": "请在终端中继续", "All connections": "全部连接", "Connections": "连接", "No services connected": "尚未连接服务", "Advanced": "高级", "Connect your mailbox": "连接你的邮箱",
  "Connect a calendar": "连接日历", "Reconnect {service}": "重新连接 {service}", "Connected": "已连接",
  "Not connected": "未连接", "Expired": "授权已失效", "Credentials saved": "已保存凭据", "Source available": "来源可用",
  "Read failed": "读取失败", "Stale since {date}": "自 {date} 起未读到新内容", "No new reads for {n} days": "已有 {n} 天未读到新内容",
  "Connect": "连接", "Reconnect": "重新连接", "WeChat": "微信", "Google Calendar": "Google 日历", "Outlook Calendar": "Outlook 日历"
});

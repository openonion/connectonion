// Every To Do row: circle completes, swipe left (or Delete) dismisses. Marks persist on the Host.
const TODO_SWIPE = 72;

function todoCircle(done, onclick, why = {}) {
  const circle = el("button", { type: "button", class: "bau-circle waiting-check" + (done ? " done" : ""),
    "aria-label": t(done ? "Undo" : "Done"), "aria-pressed": done ? "true" : "false",
    text: done ? "✓" : "", ...why });
  circle.onclick = event => { event.preventDefault?.(); event.stopPropagation?.(); onclick(); };
  return circle;
}
function todoDeleteButton(onclick, why = {}) {
  const button = el("button", { type: "button", class: "todo-delete", text: t("Delete"),
    "aria-label": t("Delete"), ...why });
  button.onclick = event => { event.preventDefault?.(); event.stopPropagation?.(); onclick(); };
  return button;
}
function bindTodoSwipe(row, onDelete) {
  if (!row?.addEventListener || !liveHere()) return row;
  let startX = 0, startY = 0, dx = 0, tracking = false, swiping = false;
  const reset = () => { row.style.transform = ""; row.classList.remove("todo-swiping"); };
  row.addEventListener("pointerdown", event => {
    if (event.button || event.target.closest("button, a, summary, input, textarea, select")) return;
    startX = event.clientX; startY = event.clientY; dx = 0; tracking = true; swiping = false;
  });
  row.addEventListener("pointermove", event => {
    if (!tracking) return;
    dx = event.clientX - startX;
    const dy = event.clientY - startY;
    if (!swiping && Math.abs(dx) < 8 && Math.abs(dy) < 8) return;
    if (!swiping && Math.abs(dy) > Math.abs(dx)) { tracking = false; reset(); return; }
    swiping = true;
    row.classList.add("todo-swiping");
    row.style.transform = "translateX(" + Math.min(0, dx) + "px)";
  });
  const finish = () => {
    if (!tracking) return;
    tracking = false;
    const gone = swiping && dx <= -TODO_SWIPE;
    reset();
    if (gone) onDelete();
  };
  row.addEventListener("pointerup", finish);
  row.addEventListener("pointercancel", () => { tracking = false; reset(); });
  row.addEventListener("keydown", event => {
    if (event.key !== "Delete" && event.key !== "Backspace") return;
    if (event.target.closest("input, textarea, [contenteditable='true']")) return;
    event.preventDefault();
    onDelete();
  });
  if (!row.hasAttribute("tabindex")) row.setAttribute("tabindex", "0");
  return row;
}
function dressTodoRow(row, { contactName, done, onComplete, onUndo, onDelete, why = {} }) {
  if (!row || typeof row !== "object") return row;
  if (contactName && row.querySelector) {
    const link = row.querySelector(".waiting-name");
    const avatar = row.querySelector(":scope > .msg-avatar");
    if (link && avatar) {
      link.setAttribute("aria-label", contactName);
      link.title = contactName;
      avatar.replaceWith(link);
      link.replaceChildren(avatar);
    }
  }
  if (row.classList) row.classList.add("todo-swipe");
  else row.class = ((row.class || "") + " todo-swipe").trim();
  const circle = todoCircle(done, done ? onUndo : onComplete, why);
  if (row.insertBefore) row.insertBefore(circle, row.firstChild);
  else row.children = [circle, ...(row.children || [])];
  if (!done) {
    const extra = todoDeleteButton(onDelete, why);
    if (row.appendChild) row.appendChild(extra);
    else row.children = [...(row.children || []), extra];
  }
  return bindTodoSwipe(row, onDelete);
}
function todoMarkClosed(key) {
  return ["done", "deleted"].includes(REM.todo_marks?.[key]?.state);
}
function todoUndoNotice(words, undo) {
  document.getElementById("done-notice")?.remove();
  const button = el("button", { type: "button", text: t("Undo") });
  const notice = el("div", { id: "done-notice", class: "done-notice", role: "status" },
    [el("span", { text: words }), button]);
  button.onclick = undo;
  document.body.appendChild(notice);
}
async function markTodoKey(key, state, title) {
  if (!liveHere()) return false;
  REM.todo_marks = { ...(REM.todo_marks || {}) };
  const previous = REM.todo_marks[key];
  if (state === "open") delete REM.todo_marks[key];
  else REM.todo_marks[key] = { state, title, at: new Date().toISOString(),
    task: key.startsWith("ms:") ? (REM.todos?.tasks || []).find(task => "ms:" + task.id === key) : undefined };
  if (state === "open" && key.startsWith("ms:") && REM.todos?.tasks && previous?.task
      && !REM.todos.tasks.some(task => task.id === previous.task.id))
    REM.todos.tasks = [...REM.todos.tasks, previous.task];
  const reply = await hostPost("/rem/todo-mark", { key, state, title, device: navigator.platform || "browser" });
  if (!reply.ok) {
    if (previous) REM.todo_marks[key] = previous;
    else delete REM.todo_marks[key];
    return false;
  }
  return true;
}
async function markTaskCard(card, state) {
  if (!liveHere()) return false;
  const reply = await hostPost("/rem/task-mark", { task: card.task, revision: card.revision, state,
    device: navigator.platform || "browser" });
  if (!reply.ok) return false;
  if (state === "open" && reply.question)
    REM.task_questions = [...(REM.task_questions || []).filter(row => row.task !== card.task), reply.question];
  else
    REM.task_questions = (REM.task_questions || []).filter(row => row.task !== card.task);
  return true;
}
function closeMicrosoftTodo(task, state) {
  const key = "ms:" + task.id;
  markTodoKey(key, state, task.title).then(ok => {
    if (!ok) return;
    if (state !== "open") todoUndoNotice(t(state === "done" ? "Marked done" : "Deleted"),
      () => closeMicrosoftTodo(task, "open"));
    redrawKeepingScroll();
  });
}
function closeConnectionTask(task, state) {
  const key = task.mark || ("connection:" + (task.row?.id || task.group || task.title));
  markTodoKey(key, state, task.title).then(ok => {
    if (!ok) return;
    if (state !== "open") todoUndoNotice(t(state === "done" ? "Marked done" : "Deleted"),
      () => closeConnectionTask(task, "open"));
    redrawKeepingScroll();
  });
}
function closeTaskCard(card, state) {
  markTaskCard(card, state).then(ok => {
    if (!ok) return;
    if (state !== "open") todoUndoNotice(t(state === "done" ? "Marked done" : "Deleted"),
      () => closeTaskCard(card, "open"));
    redrawKeepingScroll();
  });
}
Object.assign(UI.zh, {
  "Delete": "删除", "Deleted": "已删除", "Marked done": "已完成"
});

function editableMail(draft) {
  return draft?.revision && draft.status === "prepared" && !draft.channel_defect && liveHere() &&
    !REM.shared && privacyLevel !== "public";
}
// Keep local edits in this tab only. Files and Bcc never go into browser storage.
const mailEdits = new Map();
function warnUnsavedMail(event) {
  if (mailEdits.size) { event.preventDefault(); event.returnValue = ""; }
}
function confirmMail(edit, sender, files, count, held) {
  const title = t("Send to {count} recipients?", {count});
  const dialog = el("dialog", {class:"mail-confirm", "aria-label":title});
  const cancel = el("button", {type:"button", class:"btn-quiet", text:t("Cancel")});
  const confirm = el("button", {type:"button", class:"btn-act", text:t("Confirm send")});
  const details = el("dl");
  for (const [label, value] of [["From",sender], ["To",edit.to], ["Cc",edit.cc], ["Bcc",edit.bcc],
    ["Subject",edit.subject], ["Reply body",edit.body], ["Attachments",files.map(f => f.name + " · " + f.size + " B").join("\n") || "0"]]) {
    if (value) details.append(el("dt", {text:t(label)}), el("dd", {text:value}));
  }
  dialog.append(el("h2", {text:title}), details);
  if (!files.length && /attach|附件/i.test(edit.body))
    dialog.append(el("strong", {role:"alert", text:t("No file attached. Send anyway?")}));
  dialog.append(el("p", {text:t(held ? "Undo is available for 10 minutes." : "Sends immediately. Cannot undo.")}),
    el("footer", {}, [cancel, confirm]));
  cancel.onclick = () => dialog.close();
  confirm.onclick = () => dialog.close("send");
  document.body.append(dialog);
  dialog.showModal();
  cancel.focus({preventScroll:true});
  dialog.scrollTop = 0;
  return new Promise(resolve => {
    dialog.onclose = () => { dialog.remove(); resolve(dialog.returnValue === "send"); };
  });
}
function mailReview(draft, onSent) {
  const form = el("fieldset", {class: "mail-review private", "data-level": draft.private ? "sensitive" : "personal"});
  form.append(el("legend", {text:t(draft.private ? "Sensitive" : "Personal")}));
  const keyForDraft = draft.id + ":" + draft.version;
  const cached = mailEdits.get(keyForDraft);
  const fields = {}, files = [...(cached?.files || draft.files || [])];
  let revision = cached?.revision ?? draft.revision;
  for (const [key, label] of Object.entries({from:"From", to:"To", cc:"Cc", bcc:"Bcc", subject:"Subject", body:"Reply body"})) {
    const input = fields[key] = el(["subject","from"].includes(key) ? "input" : "textarea",
      {class:"control-field", rows:key === "body" ? 6 : 1, "aria-label":t(label)});
    input.value = cached?.values[key] ?? draft[key] ?? "";
    if (cached?.selection?.key === key) input.setSelectionRange(cached.selection.start, cached.selection.end);
    input.readOnly = key === "from";
    form.append(el("label", {}, [el("span", {text:t(label)}), input]));
  }
  const scope = el("strong", {role:"status"});
  const addresses = [fields.to, fields.cc, fields.bcc];
  const recipients = () => addresses.flatMap(field => field.value.split(",")).filter(s => s.trim());
  for (const field of addresses) field.classList.add("mail-address");
  // Older WebKit needs the actual wrapped height after opening a collapsed draft.
  if (!globalThis.CSS?.supports("field-sizing", "content") && typeof ResizeObserver !== "undefined") {
    for (const field of addresses) {
      const fit = () => {
        if (!field.clientWidth) return;
        field.style.height = "auto";
        field.style.height = (field.scrollHeight + field.offsetHeight - field.clientHeight) + "px";
      };
      new ResizeObserver(fit).observe(field);
      form.addEventListener("input", fit);
      document.fonts?.ready.then(fit);
    }
  }
  function recount() {
    scope.textContent = t("{count} recipients", {count:recipients().length});
  }
  const values = () => Object.fromEntries(Object.entries(fields).map(([key, input]) => [key, input.value]));
  function remember() {
    const key = Object.keys(fields).find(k => fields[k] === document.activeElement);
    const input = fields[key];
    const selection = input && {key, start:input.selectionStart, end:input.selectionEnd};
    const log = form.closest(".bot-log");
    window.addEventListener("beforeunload", warnUnsavedMail);
    mailEdits.set(keyForDraft, {revision, values:values(), files:[...files], selection, scroll:log?.scrollTop});
  }
  if (cached) {
    form.dataset.dirty = "yes";
    form.restoreScroll = cached.scroll;
  }
  form.oninput = () => { form.dataset.dirty = "yes"; recount(); remember(); };
  form.onselect = () => { if (form.dataset.dirty) remember(); };
  requestAnimationFrame(() => {
    const log = form.closest(".bot-log");
    if (log) log.addEventListener("scroll", () => {
      const edit = mailEdits.get(keyForDraft);
      if (edit && form.isConnected) edit.scroll = log.scrollTop;
    }, {passive:true});
  });
  recount();
  const clear = el("button", {type:"button", class:"btn-quiet", text:t("Clear Cc")});
  clear.onclick = () => { fields.cc.value = ""; fields.cc.dispatchEvent(new Event("input", {bubbles:true})); };
  form.append(el("div", {}, [scope, clear]));
  const link = (file, source) => el("a", {target:"_blank", rel:"noopener", text:file.name + " · " + file.size + " B",
    href:"/rem/attachment?id=" + encodeURIComponent(source)});
  const originals = writerMail(draft).original?.files || [];
  if (originals.length) form.append(el("div", {}, [el("strong", {text:t("Original attachments")}),
    ...originals.map(file => link(file, file.source))]));
  const list = el("div"), upload = el("input", {type:"file", multiple:"", "aria-label":t("Attachments")});
  function drawFiles() {
    list.replaceChildren(...files.map((file, i) => {
      const remove = el("button", {type:"button", class:"btn-quiet", text:t("Remove")});
      remove.onclick = () => { files.splice(i, 1); form.oninput(); drawFiles(); };
      return el("div", {}, [file.id ? link(file, "draft:" + draft.id + ":" + file.id + ":" + file.name)
        : el("span", {text:file.name + " · " + file.size + " B"}), remove]);
    }));
  }
  upload.onchange = () => { files.push(...upload.files); form.oninput(); upload.value = ""; drawFiles(); };
  drawFiles();
  const status = el("p", {role:"status"});
  const save = el("button", {type:"button", class:"btn-quiet", text:t("Save reply")});
  const send = el("button", {type:"button", class:"btn-act", text:t("Send")});
  form.append(el("label", {}, [el("span", {text:t("Attachments")}), upload]), list, el("div", {}, [save,send]), status);
  const discard = el("button", {type:"button", class:"btn-quiet", text:t("Discard local edits")});
  discard.onclick = () => {
    mailEdits.delete(keyForDraft);
    form.replaceWith(mailReview(draft, onSent));
  };
  if (cached && cached.revision !== draft.revision) {
    status.textContent = t("Draft changed. Copy your edits before reopening the latest version.");
    save.disabled = send.disabled = true;
    form.append(discard);
    return form;
  }
  const item = (REM.approval_outcomes || []).find(i => i.kind === "reply" && i.draft_id === draft.id);
  async function submit(deliver) {
    if (form.disabled) return;
    if (files.reduce((sum, f) => sum + f.size, 0) > 3000000) return status.textContent = t("Attachments exceed 3 MB");
    const edit = {...values(), revision, files:[]};
    const snapshot = [...files];
    form.disabled = true;
    if (deliver && !await confirmMail(edit, draft.from, snapshot, recipients().length, !!item)) return;
    if (!form.isConnected) return;
    status.textContent = t("Working…");
    for (const file of snapshot) {
      if (file.id) { edit.files.push(file); continue; }
      const bytes = new Uint8Array(await file.arrayBuffer());
      let raw = "";
      for (let i = 0; i < bytes.length; i += 8192) raw += String.fromCharCode(...bytes.subarray(i, i + 8192));
      edit.files.push({name:file.name, data:btoa(raw)});
    }
    const saved = await hostPost("/rem/draft", {action:"save", id:draft.id, edit});
    if (!saved.ok || !saved.revision) {
      status.textContent = saved.error || t("Could not update draft");
      if (saved.code === 409) {
        discard.textContent = t("Discard edits and reload");
        discard.onclick = () => { mailEdits.delete(keyForDraft); reloadOnto(); };
        form.append(discard);
      }
      return;
    }
    mailEdits.delete(keyForDraft);
    delete form.dataset.dirty;
    revision = saved.revision;
    Object.assign(draft, saved);
    files.splice(0, files.length, ...saved.files);
    drawFiles();
    if (!deliver) return status.textContent = t("Reply saved for approval");
    const response = item ? await hostPost("/rem/approve", {ids:[item.id], revisions:{[item.id]:revision}})
      : await hostPost("/rem/draft", {action:"send", id:draft.id, revision});
    const result = item ? response.results?.find(i => i.id === item.id) : {status:"sent"};
    if (!response.ok || !["sent","held","scheduled"].includes(result?.status))
      return status.textContent = response.error || result?.error || t("Could not update draft");
    draft.status = result.status;
    if (item) {
      REM.approval_outcomes = REM.approval_outcomes.filter(i => i.id !== item.id);
      REM.approval_pending = [...(REM.approval_pending || []), {...item, ...result}];
    }
    form.replaceChildren(el("p", {role:"status", text:(result.status === "sent" ? t("Sent") : approvalStatus(result)) + " · " + fields.to.value}));
    if (result.status === "held") {
      const undo = el("button", {type:"button", class:"btn-quiet", text:t("Undo")});
      undo.onclick = async () => {
        undo.disabled = true;
        const response = await hostPost("/rem/approve", {action:"undo", ids:[item.id]});
        const row = response.results?.[0];
        if (row?.status !== "cancelled") {
          undo.disabled = false;
          status.textContent = row?.error || response.error || t("Could not update draft");
          return;
        }
        REM.approval_pending = REM.approval_pending.filter(i => i.id !== item.id);
        REM.approval_outcomes.push(item);
        draft.status = "prepared";
        form.replaceWith(mailReview(draft, onSent));
      };
      form.append(undo, status);
      status.textContent = "";
    }
    if (result.status === "sent") onSent?.();
  }
  function run(deliver) {
    if (form.disabled) return;
    submit(deliver).catch(error => { status.textContent = error.message; }).finally(() => {
      form.disabled = false;
      if (form.isConnected && send.isConnected) (deliver ? send : save).focus({preventScroll:true});
    });
  }
  save.onclick = () => run(false);
  send.onclick = () => run(true);
  return form;
}

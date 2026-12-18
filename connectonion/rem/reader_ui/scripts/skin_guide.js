// The export module owns the token inventory and resolves the current skin and theme.
function guideWords(en, zh) { return uiLanguage === "zh" ? zh : en; }
function guideSection(name, children, cls = "") {
  return el("section", { class: "guide-section " + cls }, [el("h2", { text: name }), ...children]);
}
function guideButton(label, cls, attrs = {}) {
  return el("button", { type: "button", class: cls, "data-action": "", text: label, ...attrs });
}
function guideValue(name) { return el("code", { "data-guide-token": name }); }

// These are the roles used by the examples. Their values come from skinGuideSpec().
function guidePalette(tokens) {
  const roles = new Map([
    ["--canvas", guideWords("Canvas", "页面")], ["--paper", guideWords("Sheet", "纸面")],
    ["--well", guideWords("Inset", "内嵌区")], ["--rule", guideWords("Divider", "分隔线")],
    ["--ink", guideWords("Text", "正文")], ["--grey", guideWords("Secondary text", "辅助文字")],
    ["--green", guideWords("Primary action", "主操作")], ["--viridian", guideWords("Active edge", "选中标记")],
    ["--red", guideWords("Warning", "警示")]
  ]);
  const shown = new Set(tokens.map(token => token.name));
  return el("dl", { class: "guide-palette" }, [...roles].filter(([name]) => shown.has(name)).map(([name, label]) =>
    el("div", { class: "guide-color" }, [
      el("dt", {}, [el("i", { class: "guide-swatch", "aria-hidden": "true", style: "background:var(" + name + ")" }), label]),
      el("dd", {}, [guideValue(name)])
    ])));
}

function guideScale(spec) {
  const group = id => spec.groups.find(item => item.id === id).tokens;
  const sizes = new Map([["--s-head", guideWords("Heading", "标题")], ["--s-body", guideWords("Body text", "正文")],
    ["--s-ui", guideWords("Label", "标签")]]);
  const type = group("type").filter(token => sizes.has(token.name)).map(token =>
    el("div", {}, [el("dt", { class: "guide-type-" + token.name.slice(4), text: sizes.get(token.name) }),
      el("dd", {}, [guideValue(token.name)])]));
  const spaces = group("spacing").filter(token => /^--u\d+$/.test(token.name)).map(token =>
    el("div", {}, [el("dt", {}, [el("code", { text: token.name })]), el("dd", {}, [
      el("i", { "aria-hidden": "true", style: "width:var(" + token.name + ")" }), guideValue(token.name)])]));
  return el("div", { class: "guide-scales" }, [
    guideSection(guideWords("Type scale", "字号"), [el("dl", { class: "guide-type" }, type)]),
    guideSection(guideWords("Spacing", "间距"), [el("dl", { class: "guide-spacing" }, spaces)])
  ]);
}

function guideRecord() {
  return el("article", { class: "guide-paper sheet-scroll reader-sheet" }, [
    el("span", { class: "chip reader-tag", text: guideWords("Field notes", "走访笔记") }),
    el("h3", { text: guideWords("A visit to the city archive", "市档案馆走访") }),
    el("p", { class: "reader-prose", text: guideWords("The reading room keeps its oldest street maps in shallow drawers.",
      "阅览室里，最早的街道地图都平放在浅抽屉中。") }),
    el("aside", { class: "entry-drawn reader-inset" }, [el("span", { class: "entry-label", text: guideWords("Inset", "内嵌区") }),
      el("span", { text: guideWords("Map collection · Reading room", "地图收藏 · 阅览室") })])
  ]);
}

function guidePreviewDialog() {
  const close = dismissControl("ibtn", { label: guideWords("Close preview", "关闭预览") });
  const dialog = el("dialog", { class: "guide-dialog", "aria-label": guideWords("Record preview", "记录预览") }, [
    el("header", {}, [el("strong", { text: guideWords("Record preview", "记录预览") }), close]), guideRecord()
  ]);
  close.onclick = () => dialog.close();
  return dialog;
}

function guideDirectory(dialog) {
  const peek = guideButton(guideWords("Preview", "预览"), "btn-action");
  peek.onclick = () => { dialog.showModal(); dialog.querySelector(".dismiss-control").focus(); };
  dialog.addEventListener("close", () => peek.focus());
  const empty = guideButton(guideWords("No preview", "暂无预览"), "btn-action", { disabled: "",
    title: guideWords("An empty draft has no preview", "草稿还没有可预览的内容") });
  const row = (title, tag, action) => el("li", { class: "guide-record-row reader-row" }, [
    el("div", {}, [el("strong", { text: title }), el("span", { class: "chip reader-tag", text: tag })]), action
  ]);
  const draft = row(guideWords("Untitled draft", "未命名草稿"), t("Draft"), empty);
  const record = row(guideWords("A visit to the city archive", "市档案馆走访"), guideWords("Field notes", "走访笔记"), peek);
  const records = [record, draft], labels = [t("All"), guideWords("With a preview", "可预览")];
  const find = el("input", { class: "key-search control-field", type: "search", autocomplete: "off" });
  const clear = guideButton(t("Clear"), "btn-quiet");
  const status = el("span", { class: "reader-status guide-result", role: "status" });
  const emptyLine = el("div", { class: "reader-empty guide-empty", text: guideWords("No matching records.", "没有匹配的记录。") });
  let previewOnly = false;
  const filters = labels.map((label, i) => {
    const button = el("button", { type: "button", class: "theme-btn control-choice", "aria-pressed": String(i === 0), text: label });
    button.onclick = () => {
      filters.forEach((item, n) => {
        item.setAttribute("aria-pressed", String(n === i));
        item.classList.toggle("active", n === i);
      });
      previewOnly = i === 1;
      draw();
    };
    return button;
  });
  filters[0].classList.add("active");
  const focus = guideButton(guideWords("Show keyboard focus", "查看键盘焦点"), "btn-quiet");
  focus.onclick = () => { peek.classList.add("guide-focus-example"); peek.focus(); };
  peek.onblur = () => peek.classList.remove("guide-focus-example");
  function draw() {
    const query = find.value.trim().toLocaleLowerCase();
    for (const item of records) item.hidden = (previewOnly && item === draft) || !item.firstElementChild.textContent.toLocaleLowerCase().includes(query);
    const count = records.filter(item => !item.hidden).length;
    status.textContent = uiLanguage === "zh" ? count + " 条记录" : count + (count === 1 ? " record" : " records");
    emptyLine.hidden = count > 0;
    clear.disabled = !find.value;
    focus.disabled = record.hidden;
  }
  find.oninput = draw;
  clear.onclick = () => { find.value = ""; draw(); find.focus(); };
  draw();
  return [el("div", { class: "guide-finder" }, [el("label", {}, [
    el("span", {}, [icon("search"), guideWords("Find a sample record", "查找示例记录")]), find]), clear]),
    el("div", { class: "guide-options" }, [el("div", { class: "theme-switch guide-filters", role: "group", "aria-label": t("Filter") }, filters), status]),
    el("ul", { class: "guide-records sheet-scroll reader-sheet" }, records), emptyLine, focus];
}

function guideComponents() {
  const dialog = guidePreviewDialog(), labels = [guideWords("Directory", "目录"), guideWords("Reading", "阅读")];
  const panels = [guideDirectory(dialog), [guideRecord()]].map((children, i) =>
    el("div", { id: "guide-panel-" + i, role: "tabpanel", "aria-labelledby": "guide-tab-" + i, tabindex: "0" }, children));
  const tabs = labels.map((label, i) => {
    const tab = el("button", { id: "guide-tab-" + i, class: "theme-btn control-tab", type: "button", role: "tab",
      "aria-controls": panels[i].id, text: label });
    tab.onclick = () => select(i);
    tab.onkeydown = event => {
      const next = { ArrowLeft: 1 - i, ArrowRight: 1 - i, Home: 0, End: 1 }[event.key];
      if (next === undefined) return;
      event.preventDefault();
      select(next);
      tabs[next].focus();
    };
    return tab;
  });
  function select(index) {
    tabs.forEach((tab, i) => {
      tab.tabIndex = i === index ? 0 : -1;
      tab.setAttribute("aria-selected", String(i === index));
      tab.classList.toggle("active", i === index);
      panels[i].hidden = i !== index;
    });
  }
  select(0);
  return guideSection(guideWords("Reader components", "阅读器组件"), [
    el("div", { class: "guide-tabs theme-switch", role: "tablist", "aria-label": t("View") }, tabs),
    el("div", { class: "guide-canvas" }, panels), dialog,
    el("dl", { class: "guide-frame" }, [
      el("div", {}, [el("dt", { text: guideWords("Content width", "内容宽度") }), el("dd", { class: "guide-width" })]),
      el("div", {}, [el("dt", { text: guideWords("Navigation", "导航") }), el("dd", { class: "guide-nav" })])
    ])
  ]);
}

function guideTokenList(groups) {
  const names = { palette: "配色", type: "字体", spacing: "间距", layout: "布局", radii: "圆角", emphasis: "强调", motion: "动效" };
  return el("details", { class: "guide-tokens" }, [
    el("summary", { text: guideWords("All design tokens", "全部设计变量") }),
    ...groups.map(group => el("section", {}, [el("h3", { text: guideWords(group.label, names[group.id]) }),
      el("dl", { "data-guide-group": group.id })]))
  ]);
}

function guideLayoutAndActivity() {
  const frames = [
    ["reading", guideWords("Reading", "阅读"), guideWords("Single text column", "单栏正文")],
    ["directory", guideWords("Directory", "目录"), guideWords("Aligned rows", "对齐的列表行")],
    ["workspace", guideWords("Workspace", "工作区"), guideWords("Main and supporting panes", "主栏与辅助栏")]
  ];
  const days = [0, 1, 2, 4, 3, 0, 2], total = days.reduce((sum, n) => sum + n, 0);
  const weekdays = uiLanguage === "zh" ? ["一", "二", "三", "四", "五", "六", "日"] : ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  return el("details", { class: "guide-patterns" }, [
    el("summary", { text: guideWords("Page layouts and activity", "页面布局与活动") }),
    el("div", { class: "guide-frames" }, frames.map(([key, label, detail]) => el("figure", {}, [
      el("div", { class: "guide-mini " + key, "aria-hidden": "true" }, [el("i"), el("i"), el("i")]),
      el("figcaption", {}, [el("b", { text: label }), el("span", { text: detail })])
    ]))),
    el("figure", { class: "night-card guide-activity" }, [
      el("figcaption", {}, [el("strong", { text: guideWords("Sample week", "示例周") }),
        el("span", { text: total + guideWords(" updates", " 次更新") })]),
      el("ol", { class: "pd-card" }, days.map((count, i) => el("li", {}, [
        el("span", { class: "pa-c l" + count, "aria-hidden": "true" }), el("span", { text: weekdays[i] }), el("b", { text: String(count) })
      ])))
    ])
  ]);
}

function updateGuideValues(guide, spec) {
  const values = new Map();
  for (const group of spec.groups) {
    const list = guide.querySelector('[data-guide-group="' + group.id + '"]');
    const names = new Set(group.tokens.map(token => token.name));
    const rows = new Map([...list.children].map(row => [row.dataset.name, row]));
    for (const token of group.tokens) {
      values.set(token.name, token.value);
      if (!rows.has(token.name)) list.append(el("div", { "data-name": token.name }, [
        el("dt", {}, [el("code", { text: token.name })]), el("dd", {}, [guideValue(token.name)])
      ]));
    }
    for (const [name, row] of rows) {
      const hidden = !names.has(name);
      if (row.hidden !== hidden) row.hidden = hidden;
    }
  }
  for (const node of guide.querySelectorAll("[data-guide-token]")) {
    const value = values.get(node.dataset.guideToken);
    if (value !== undefined && node.textContent !== value) node.textContent = value;
  }
}

function refreshSkinGuide() {
  const guide = document.querySelector(".skin-guide");
  if (guide) updateSkinGuide(guide, skinGuideSpec());
}
function updateSkinGuide(guide, spec) {
  const main = guide.parentElement, frame = getComputedStyle(main);
  const width = main.clientWidth - parseFloat(frame.paddingLeft) - parseFloat(frame.paddingRight);
  const tabbar = document.getElementById("tabbar");
  const fields = { "#guide-title": t("{skin} design guide", { skin: t(spec.name) }), ".guide-mode": t(spec.mode === "dark" ? "Dark" : "Light"),
    ".guide-width": Math.round(width) + " px",
    ".guide-nav": tabbar?.getClientRects().length ? guideWords("Bottom tabs", "底部标签栏") : guideWords("Side rail", "侧边栏") };
  for (const [selector, value] of Object.entries(fields)) {
    const node = guide.querySelector(selector);
    if (node.textContent !== value) node.textContent = value;
  }
  updateGuideValues(guide, spec);
  guide.querySelector(".skin-guide-export")?.updateSpec?.(spec);
}

function renderSkinGuide(main) {
  const mounted = main.querySelector(":scope > .skin-guide"), spec = skinGuideSpec();
  if (mounted && mounted.lang === uiLanguage) { updateSkinGuide(mounted, spec); return; }
  const settings = guideButton(t("Back to Settings"), "btn-quiet guide-settings", {
    "data-action": "quiet", "aria-haspopup": "dialog", "aria-controls": "settings"
  });
  settings.prepend(icon("right"));
  settings.onclick = () => {
    settings.focus({ preventScroll: true });
    openSettings();
    document.querySelector("#settings .settings-advanced").open = true;
    document.querySelector("#settings .settings-skin-guide").focus();
  };
  const guide = el("article", { class: "skin-guide", lang: uiLanguage, "aria-labelledby": "guide-title" }, [
    el("header", { class: "guide-head" }, [settings, el("h1", { id: "guide-title", tabindex: "-1" }),
      el("span", { class: "guide-mode" }), skinGuideExport()]),
    el("section", { class: "guide-identity", "aria-labelledby": "guide-palette-title" }, [
      el("h2", { id: "guide-palette-title", text: guideWords("Palette", "配色") }),
      guidePalette(spec.groups.find(group => group.id === "palette").tokens)
    ]),
    guideComponents(), guideScale(spec), guideLayoutAndActivity(), guideTokenList(spec.groups)
  ]);
  main.replaceChildren(guide);
  updateSkinGuide(guide, spec);
}

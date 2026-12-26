// Role names are UI translation keys. Values always come from the active reader's CSS cascade.
const SKIN_GUIDE_TOKEN_GROUPS = [
  ["palette", "Palette", {
    "--canvas": "Page canvas", "--rail-bg": "Navigation background", "--paper": "Page sheet",
    "--raised": "Raised surface", "--well": "Inset surface", "--rule": "Divider",
    "--ink": "Primary text", "--grey": "Secondary text", "--pencil": "Inference stroke",
    "--green": "Primary action fill", "--on-green": "Primary action text",
    "--viridian": "Activity and selection accent", "--viridian-bright": "Bright activity signal",
    "--viridian-wash": "Activity wash", "--red": "Warning and sensitive content",
    "--rose-bright": "Bright warning signal", "--amber": "Personal content",
    "--night": "Instrument surface", "--night-2": "Instrument inset", "--night-ink": "Instrument text",
    "--night-sub": "Instrument secondary text", "--night-rule": "Instrument divider", "--night-amber": "Instrument warning",
    "--kind-people": "People graph nodes", "--kind-orgs": "Organisation graph nodes",
    "--portrait-ink": "Bot portrait ink", "--portrait-paper": "Bot portrait paper",
    "--portrait-correspondence": "Correspondence portrait", "--portrait-research": "Research portrait",
    "--portrait-product": "Product portrait", "--portrait-code": "Code portrait",
    "--portrait-marketing": "Marketing portrait", "--portrait-creator": "Creator portrait",
    "--kind-projects": "Project graph nodes", "--kind-notes": "Note graph nodes",
    "--heat-0": "No activity", "--heat-1": "Low activity", "--heat-2": "Moderate activity",
    "--heat-3": "High activity", "--heat-4": "Peak activity",
    "--fill-hover": "Hover fill", "--fill-press": "Pressed fill", "--fill-chip": "Tag fill",
    "--tint-red": "Sensitive content tint", "--tint-amber": "Personal content tint",
    "--mark-bg": "Evidence highlight", "--scrim": "Sheet scrim", "--veil": "Panel veil",
    "--overlay": "Writer backdrop", "--frost": "Privacy cover fill", "--underline": "Link underline"
  }],
  ["type", "Typography", {
    "--font": "Text family", "--mono": "Code and path family", "--s-display": "Display size",
    "--s-head": "Heading size", "--s-title": "Title size", "--s-lead": "Lead size",
    "--s-body": "Body size", "--s-ui": "Label size", "--s-meta": "Caption size",
    "--heading": "Heading family", "--w-display": "Heading weight",
    "--w-regular": "Regular weight", "--w-bold": "Emphasis weight", "--track-display": "Display tracking",
    "--lh-tight": "Display leading", "--lh-head": "Heading leading", "--lh-ui": "Label leading",
    "--lh-body": "Body leading", "--lh-read": "Reading leading"
  }],
  ["spacing", "Spacing", {
    "--u1": "Spacing step 1", "--u2": "Spacing step 2", "--u3": "Spacing step 3",
    "--u4": "Spacing step 4", "--u5": "Spacing step 5", "--u6": "Spacing step 6"
  }],
  ["layout", "Layout", {
    "--bot-measure": "Bot card column width",
    "--measure": "Reading column measure", "--measure-read": "Prose measure", "--rail": "Supporting column width",
    "--gap": "Column gap", "--measure-wide": "Wide frame measure", "--page-gutter": "Page frame gutter",
    "--control-size": "Action target size"
  }],
  ["radii", "Radii", {
    "--radius": "Control radius", "--r-card": "Card radius", "--r-inner": "Inset radius",
    "--r-pill": "Chip radius", "--round": "Circular radius", "--r-org": "Organisation mark radius",
    "--r-cell": "Cell radius"
  }],
  ["emphasis", "Emphasis", {
    "--hair": "Hairline width", "--rule-heavy": "Strong rule width", "--fuse": "Timeline stroke width",
    "--e1": "Sheet elevation", "--e2": "Raised panel elevation", "--e3": "Menu and dialog elevation",
    "--e-ring": "Outline ring", "--e-ink": "Ink emphasis ring", "--e-signal": "Selected answer ring",
    "--e-fuse": "Overdue ring", "--e-green": "Primary action lift",
    "--frost-grain": "Privacy cover texture", "--frost-grain-size": "Privacy grain size", "--frost-blur": "Privacy blur"
  }],
  ["motion", "Motion", {
    "--t-active": "Running Bot pulse duration",
    "--t-press": "Press duration", "--t-state": "State transition duration", "--t-draw": "Draw duration",
    "--t-stagger": "Stagger interval", "--t-burn": "Fuse animation duration", "--t-ember": "Pulse duration",
    "--t-night": "Night animation duration", "--t-spin": "Spinner duration", "--ease-out": "Ease out",
    "--ease-even": "Steady easing", "--spring": "Control spring", "--spring-soft": "Reveal spring"
  }]
];

function skinGuideSpec() {
  const root = document.documentElement;
  const skin = root.dataset.skin || "porcelain", theme = root.dataset.theme || "auto";
  const name = REM_SKINS.find(([id]) => id === skin)?.[1] || skin;
  const style = getComputedStyle(root);
  const groups = SKIN_GUIDE_TOKEN_GROUPS.map(([id, label, roles]) => {
    const tokens = [];
    for (const [name, role] of Object.entries(roles)) {
      const value = style.getPropertyValue(name).trim();
      if (value) tokens.push({ name, label: role, value });
    }
    return { id, label, tokens };
  });
  // tokens.css sets color-scheme to exactly one mode for both explicit and system preferences.
  return { skin, name, theme, mode: style.colorScheme, viewport: {
    width: window.innerWidth, height: window.innerHeight, coarsePointer: matchMedia("(pointer: coarse)").matches
  }, groups };
}

// A CSS font or string can include a pipe, a backtick or a non-Latin family name.
function skinGuideCode(value) {
  const text = String(value).replace(/[\r\n]+/g, " ").replace(/\|/g, "\\|");
  const longest = (text.match(/`+/g) || []).reduce((length, run) => Math.max(length, run.length), 0);
  const fence = "`".repeat(longest + 1);
  const pad = longest ? " " : "";
  return fence + pad + text + pad + fence;
}

function skinGuideMarkdown(spec = skinGuideSpec()) {
  const { skin, name, theme, mode, viewport, groups } = spec;
  const lines = [`# REM reader skin — ${name}`, "", "| Context | Value |", "| --- | --- |",
    `| Skin ID | ${skinGuideCode(skin)} |`, `| Theme preference | ${skinGuideCode(theme)} |`,
    `| Effective mode | ${skinGuideCode(mode)} |`, `| Layout viewport (CSS px) | ${viewport.width} × ${viewport.height} |`,
    `| Coarse primary pointer | ${viewport.coarsePointer} |`];
  for (const group of groups) {
    lines.push("", "## " + group.label, "", "| CSS variable | Role | Computed value |", "| --- | --- | --- |");
    for (const token of group.tokens) lines.push(`| ${skinGuideCode(token.name)} | ${token.label} | ${skinGuideCode(token.value)} |`);
  }
  const selector = skin === "porcelain" ? ':root:is(:not([data-skin]), [data-skin="porcelain"])' : `:root[data-skin="${skin}"]`;
  lines.push("", "## Customizing this skin", "",
    "- Source directory: `connectonion/rem/reader_ui/`. Token definitions and theme media queries live in `styles/tokens.css`.",
    `- The active reader selector is ${skinGuideCode(selector)}. Edit the token declarations shared with its Settings swatch so the preview follows the skin. Scope component overrides to the active reader selector.`,
    '- For explicit dark mode append `[data-theme="dark"]` to the skin selector. For system dark append `:not([data-theme="light"])` inside `@media (prefers-color-scheme: dark)`.',
    "- Values reflect the current viewport, pointer and motion settings. Keep responsive rules and variable references in source. Relative units and expressions such as `currentColor` resolve where a component uses them.",
    "", "## Shared reader components", "",
    "- Frames (`styles/page_frames.css`): routes set `#main[data-layout]` to reading, directory or workspace. All three use `--page-gutter`. Wider frames use `--measure-wide` and prose uses `--measure-read`.",
    "- Actions (`styles/action_controls.css`): use `data-action` for primary, secondary and quiet actions. Choices (`.control-choice`), tabs (`.control-tab`) and fields (`.control-field`) share the responsive minimum height `--control-size`. Expose selected, busy and disabled states to assistive technology.",
    "- Dismiss buttons (`styles/dismiss_control.css`): use `dismissControl()` for a named close button sized to `--control-size` on both axes. Return keyboard focus to the opener when a sheet closes.",
    "- Surfaces (`styles/reader_surfaces.css`): use `.reader-sheet` for raised groups, `.reader-inset` for recessed areas and `.reader-empty` for empty states. Rows, tags and status text use `.reader-row`, `.reader-tag` and `.reader-status`.",
    "- Navigation uses `aria-current` with the active rail edge or mobile tab marker. Retain native links for list and record navigation.",
    "- Keep the contrast of `--on-green` on `--green` for primary actions and `--ink` on `--paper` for reading. Preserve keyboard focus and reduced-motion rules.",
    "", "### Component markup", "",
    "The approval sheet in `scripts/waiting_and_desk.js` renders this primary action. Style its existing class and attribute within the skin scope so its click handler, accessible name and disabled state keep working.",
    "", "```html", '<button id="approval-confirm" type="button" class="btn-act" data-action="">Confirm</button>', "```",
    "", "### Registering a new skin", "",
    '1. Append a unique `["your-id", "Your Name"]` pair to `REM_SKINS` in `scripts/privacy_and_theme.js`. Add Chinese translations for `Your Name` and `Your Name skin` to `UI.zh` there. Settings builds its choices from this list in `scripts/rail_and_settings.js`.',
    '2. In `styles/tokens.css`, follow an existing skin’s paired root and Settings swatch selectors for light, explicit dark and system dark. Both read the same declarations.',
    "3. Scope any new component rules to the new ID in the component stylesheet. Check Settings and a reader page in both modes. See `docs/cli/rem-visual-system.md` and `docs/cli/rem-visual-atlas/overview.html` for the 390, 768 and 1440 px references.", "");
  return lines.join("\n");
}

Object.assign(UI.zh, {
  "Bot portrait ink": "助手头像墨色", "Bot portrait paper": "助手头像底色",
  "Correspondence portrait": "往来管家头像", "Research portrait": "深度研究员头像",
  "Product portrait": "产品大师头像", "Code portrait": "代码高手头像",
  "Marketing portrait": "营销助手头像", "Creator portrait": "自媒体助手头像",
  "Copy skin spec for AI": "复制皮肤规范给 AI", "Select spec text": "选择规范文本",
  "Skin specification (Markdown)": "皮肤规范（Markdown）",
  "Markdown selected. Use your device’s Copy command.": "已选中 Markdown。请使用设备上的“复制”命令。"
});

function skinGuideExport() {
  const copy = el("button", { type: "button", class: "btn-act skin-guide-copy", "data-action": "primary", text: t("Copy skin spec for AI") });
  const select = el("button", { type: "button", class: "btn-quiet skin-guide-select", "data-action": "quiet", text: t("Select spec text") });
  const text = el("textarea", { class: "control-field skin-guide-text skin-guide-export-text", readonly: "", hidden: "",
    rows: 8, spellcheck: "false", "aria-label": t("Skin specification (Markdown)") });
  const status = el("span", { class: "skin-guide-status", role: "status" });
  const control = el("div", { class: "skin-guide-export", role: "group", "aria-label": t("Skin specification (Markdown)") }, [copy, status, text]);
  let lastMarkdown, request = 0;
  function refreshText(markdown) {
    if (markdown === lastMarkdown) return;
    lastMarkdown = markdown;
    status.textContent = "";
    if (text.hidden) return;
    const selected = text.selectionStart === 0 && text.selectionEnd === text.value.length;
    text.value = markdown;
    if (selected) text.setSelectionRange(0, markdown.length);
  }
  function selectText() {
    lastMarkdown = skinGuideMarkdown();
    text.value = lastMarkdown;
    text.hidden = false;
    text.after(select);
    text.focus();
    text.select();
    status.textContent = t("Markdown selected. Use your device’s Copy command.");
  }
  select.onclick = () => { ++request; selectText(); };
  copy.onclick = async () => {
    const attempt = ++request;
    const markdown = skinGuideMarkdown();
    refreshText(markdown);
    status.textContent = "";
    // copyToClipboard owns its feedback timer and consumes rejections. This action needs the write result.
    try {
      await navigator.clipboard.writeText(markdown);
    } catch {
      // Covers both a missing Clipboard API and a denied write, even after a theme change.
      if (attempt === request && control.isConnected) selectText();
      return;
    }
    if (attempt === request && lastMarkdown === markdown) {
      text.hidden = true;
      select.remove();
      status.textContent = t("Copied");
    }
  };
  control.updateSpec = spec => {
    if (lastMarkdown !== undefined) refreshText(skinGuideMarkdown(spec));
  };
  return control;
}

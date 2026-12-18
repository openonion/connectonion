// The surface owns dismissal (including unsaved work and focus). This button only renders the affordance.
function dismissControl(className = "ibtn", { label = t("Close"), title = label, legacyText, existing } = {}) {
  const attrs = { "aria-label": label, title };
  const face = [icon("x")];
  if (legacyText) face.push(el("span", { class: "dismiss-caption", text: legacyText }));
  if (!existing) return el("button", { type: "button", class: className + " dismiss-control", ...attrs }, face);

  // Settings is in the static shell. Refresh its translation in place, even while the button has focus.
  for (const [name, value] of Object.entries(attrs)) existing.setAttribute(name, value);
  existing.replaceChildren(...face);
  return existing;
}

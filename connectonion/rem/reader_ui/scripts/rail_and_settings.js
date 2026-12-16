// ---------- views ----------
function route() {
  const hash = typeof location !== "undefined" ? location.hash : "";
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  return { record: params.get("r"), category: params.get("c"), query: params.get("q"), related: params.get("related") || "", heading: params.get("h"),
    view: params.get("view"), task: params.get("task"), project: params.get("project"), reviews: params.has("reviews"),
    ...Object.fromEntries(["find", "agent", "when", "from", "to", "person", "tag", "outcome", "dir", "item"].map(key => [key, params.get(key) || ""])) };
}
function railActive() {
  const { record: r, category: c, query, view, reviews } = route();
  const kind = r && r.split("/")[0];
  // The calendar lives in Today (#3152): its old addresses light Today in the rail.
  if (c === "agenda" || view === "agenda") return "today";
  return reviews ? "reviews" : view === "graph" || c === "all" || c === "knowledge" ? "knowledge" : view || c || (r ? (ACTIVITY.has(kind) ? "activity" : kind) : (query ? "search" : "today"));
}
function scheduleState(s) {
  const state = s.state || "";
  if (/^(?:Not started|Stopped|Not scheduled here)/.test(state)) return "Background updates off";
  if (/^Running in background/.test(state)) return "Nightly updates are on";
  if (/^Background needs attention/.test(state)) return "Background needs attention";
  return state;
}
function nightlyUpdatesOff() {
  return scheduleState(REM.status || {}) === "Background updates off";
}
// Every picture is copied from a published set, never drawn by hand (owner, 2026-11-17: the phone, mail and GitHub
// pictures "are not very accurate"). Interface icons are Lucide 0.468.0 (ISC), the set the rail already used (D-132);
// keys the reader had before keep their names: project is Lucide's folder, more ellipsis, skip chevrons-right,
// agent sparkles, chat message-circle, pin map-pin, right/down chevron-right/-down, doc file-text, undo undo-2,
// ext external-link; at (new) is at-sign. phone is the handset, because the fact it marks is a number, not a device.
// Strokes come from .ic, never from here, and a Lucide rect is the same shape as a path, because the sheet owns
// every radius attribute. connectonion/_licenses/rem-reader-icons.txt lists each key's source.
const ICONS = {
  "arrow-left": '<path d="M20 12H4m7-7-7 7 7 7"/>',
  "arrow-up": '<path d="M12 20V4m-7 7 7-7 7 7"/>',
  house: '<path d="M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"/><path d="M3 10a2 2 0 0 1 .709-1.528l7-5.999a2 2 0 0 1 2.582 0l7 5.999A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  "list-todo": '<path d="M4 5h4a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z"/><path d="m3 17 2 2 4-4"/><path d="M13 6h8"/><path d="M13 12h8"/><path d="M13 18h8"/>',
  bot: '<path d="M12 8V4H8"/><path d="M6 8h12a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2z"/><path d="M2 14h2"/><path d="M20 14h2"/><path d="M15 13v2"/><path d="M9 13v2"/>',
  brain: '<path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z"/><path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z"/><path d="M15 13a4.5 4.5 0 0 1-3-4 4.5 4.5 0 0 1-3 4"/><path d="M17.599 6.5a3 3 0 0 0 .399-1.375"/><path d="M6.003 5.125A3 3 0 0 0 6.401 6.5"/><path d="M3.477 10.896a4 4 0 0 1 .585-.396"/><path d="M19.938 10.5a4 4 0 0 1 .585.396"/><path d="M6 18a4 4 0 0 1-1.967-.516"/><path d="M19.967 17.484A4 4 0 0 1 18 18"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>',
  "message-square-reply": '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="m10 7-3 3 3 3"/><path d="M17 13v-1a2 2 0 0 0-2-2H7"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
  "building-2": '<path d="M6 22V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v18Z"/><path d="M6 12H4a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2"/><path d="M18 9h2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-2"/><path d="M10 6h4"/><path d="M10 10h4"/><path d="M10 14h4"/><path d="M10 18h4"/>',
  folder: '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
  key: '<path d="m15.5 7.5 2.3 2.3a1 1 0 0 0 1.4 0l2.1-2.1a1 1 0 0 0 0-1.4L19 4"/><path d="m21 2-9.6 9.6"/><circle cx="7.5" cy="15.5" r="5.5"/>',
  zap: '<path d="M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z"/>',
  // Lucide draws the lid as a rect with rx="1"; it is the same lid as a path, because the sheet owns every radius attribute.
  archive: '<path d="M3 3h18a1 1 0 0 1 1 1v3a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z"/><path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8"/><path d="M10 12h4"/>',
  ellipsis: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
  settings: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
  project: '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
  layers: '<path d="M12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83z"/><path d="M2 12a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 12"/><path d="M2 17a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 17"/>',
  more: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
  search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  skip: '<path d="m6 17 5-5-5-5"/><path d="m13 17 5-5-5-5"/>',
  agent: '<path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z"/><path d="M20 3v4"/><path d="M22 5h-4"/><path d="M4 17v2"/><path d="M5 18H3"/>',
  terminal: '<polyline points="4 17 10 11 4 5"/><line x1="12" x2="20" y1="19" y2="19"/>',
  chat: '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
  mail: '<path d="M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-12a2 2 0 0 1 2 -2z"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/>',
  phone: '<path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"/>',
  at: '<circle cx="12" cy="12" r="4"/><path d="M16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-4 8"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  quote: '<path d="M16 3a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2 1 1 0 0 1 1 1v1a2 2 0 0 1-2 2 1 1 0 0 0-1 1v2a1 1 0 0 0 1 1 6 6 0 0 0 6-6V5a2 2 0 0 0-2-2z"/><path d="M5 3a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2 1 1 0 0 1 1 1v1a2 2 0 0 1-2 2 1 1 0 0 0-1 1v2a1 1 0 0 0 1 1 6 6 0 0 0 6-6V5a2 2 0 0 0-2-2z"/>',
  pin: '<path d="M20 10c0 4.993-5.539 10.193-7.399 11.799a1 1 0 0 1-1.202 0C9.539 20.193 4 14.993 4 10a8 8 0 0 1 16 0"/><circle cx="12" cy="10" r="3"/>',
  right: '<path d="m9 18 6-6-6-6"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  activity: '<path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2"/>',
  calendar: '<path d="M8 2v4"/><path d="M16 2v4"/><path d="M5 4h14a2 2 0 0 1 2 2v14a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2z"/><path d="M3 10h18"/>',
  scale: '<path d="m16 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/><path d="m2 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/><path d="M7 21h10"/><path d="M12 3v18"/><path d="M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2"/>',
  book: '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H19a1 1 0 0 1 1 1v18a1 1 0 0 1-1 1H6.5a1 1 0 0 1 0-5H20"/>',
  doc: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5a5.5 5.5 0 0 1-5.5 5.5H11"/>',
  x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  expand: '<path d="M15 3h6v6"/><path d="M9 21H3v-6"/><path d="m21 3-7 7"/><path d="m3 21 7-7"/>',
  ext: '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  globe: '<circle cx="12" cy="12" r="10"/><path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/><path d="M2 12h20"/>',
  // Service marks are Simple Icons 16.34.0 (CC0), each the published path unchanged. .ic.solid fills them with the
  // page's ink, never the brand's colour. That set publishes no LinkedIn, Slack or Microsoft mark, so the reader
  // draws none: those handles are an @ with the service's name in words (HANDLE_MARKS).
  "brand-github": '<path d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"/>',
  "brand-x": '<path d="M14.234 10.162 22.977 0h-2.072l-7.591 8.824L7.251 0H.258l9.168 13.343L.258 24H2.33l8.016-9.318L16.749 24h6.993zm-2.837 3.299-.929-1.329L3.076 1.56h3.182l5.965 8.532.929 1.329 7.754 11.09h-3.182z"/>',
  "brand-wechat": '<path d="M8.691 2.188C3.891 2.188 0 5.476 0 9.53c0 2.212 1.17 4.203 3.002 5.55a.59.59 0 0 1 .213.665l-.39 1.48c-.019.07-.048.141-.048.213 0 .163.13.295.29.295a.326.326 0 0 0 .167-.054l1.903-1.114a.864.864 0 0 1 .717-.098 10.16 10.16 0 0 0 2.837.403c.276 0 .543-.027.811-.05-.857-2.578.157-4.972 1.932-6.446 1.703-1.415 3.882-1.98 5.853-1.838-.576-3.583-4.196-6.348-8.596-6.348zM5.785 5.991c.642 0 1.162.529 1.162 1.18a1.17 1.17 0 0 1-1.162 1.178A1.17 1.17 0 0 1 4.623 7.17c0-.651.52-1.18 1.162-1.18zm5.813 0c.642 0 1.162.529 1.162 1.18a1.17 1.17 0 0 1-1.162 1.178 1.17 1.17 0 0 1-1.162-1.178c0-.651.52-1.18 1.162-1.18zm5.34 2.867c-1.797-.052-3.746.512-5.28 1.786-1.72 1.428-2.687 3.72-1.78 6.22.942 2.453 3.666 4.229 6.884 4.229.826 0 1.622-.12 2.361-.336a.722.722 0 0 1 .598.082l1.584.926a.272.272 0 0 0 .14.047c.134 0 .24-.111.24-.247 0-.06-.023-.12-.038-.177l-.327-1.233a.582.582 0 0 1-.023-.156.49.49 0 0 1 .201-.398C23.024 18.48 24 16.82 24 14.98c0-3.21-2.931-5.837-6.656-6.088V8.89c-.135-.01-.27-.027-.407-.03zm-2.53 3.274c.535 0 .969.44.969.982a.976.976 0 0 1-.969.983.976.976 0 0 1-.969-.983c0-.542.434-.982.97-.982zm4.844 0c.535 0 .969.44.969.982a.976.976 0 0 1-.969.983.976.976 0 0 1-.969-.983c0-.542.434-.982.969-.982z"/>',
  "brand-whatsapp": '<path d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413Z"/>',
  "brand-telegram": '<path d="M11.944 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0a12 12 0 0 0-.056 0zm4.962 7.224c.1-.002.321.023.465.14a.506.506 0 0 1 .171.325c.016.093.036.306.02.472-.18 1.898-.962 6.502-1.36 8.627-.168.9-.499 1.201-.82 1.23-.696.065-1.225-.46-1.9-.902-1.056-.693-1.653-1.124-2.678-1.8-1.185-.78-.417-1.21.258-1.91.177-.184 3.247-2.977 3.307-3.23.007-.032.014-.15-.056-.212s-.174-.041-.249-.024c-.106.024-1.793 1.14-5.061 3.345-.48.33-.913.49-1.302.48-.428-.008-1.252-.241-1.865-.44-.752-.245-1.349-.374-1.297-.789.027-.216.325-.437.893-.663 3.498-1.524 5.83-2.529 6.998-3.014 3.332-1.386 4.025-1.627 4.476-1.635z"/>',
  "brand-discord": '<path d="M20.317 4.3698a19.7913 19.7913 0 00-4.8851-1.5152.0741.0741 0 00-.0785.0371c-.211.3753-.4447.8648-.6083 1.2495-1.8447-.2762-3.68-.2762-5.4868 0-.1636-.3933-.4058-.8742-.6177-1.2495a.077.077 0 00-.0785-.037 19.7363 19.7363 0 00-4.8852 1.515.0699.0699 0 00-.0321.0277C.5334 9.0458-.319 13.5799.0992 18.0578a.0824.0824 0 00.0312.0561c2.0528 1.5076 4.0413 2.4228 5.9929 3.0294a.0777.0777 0 00.0842-.0276c.4616-.6304.8731-1.2952 1.226-1.9942a.076.076 0 00-.0416-.1057c-.6528-.2476-1.2743-.5495-1.8722-.8923a.077.077 0 01-.0076-.1277c.1258-.0943.2517-.1923.3718-.2914a.0743.0743 0 01.0776-.0105c3.9278 1.7933 8.18 1.7933 12.0614 0a.0739.0739 0 01.0785.0095c.1202.099.246.1981.3728.2924a.077.077 0 01-.0066.1276 12.2986 12.2986 0 01-1.873.8914.0766.0766 0 00-.0407.1067c.3604.698.7719 1.3628 1.225 1.9932a.076.076 0 00.0842.0286c1.961-.6067 3.9495-1.5219 6.0023-3.0294a.077.077 0 00.0313-.0552c.5004-5.177-.8382-9.6739-3.5485-13.6604a.061.061 0 00-.0312-.0286zM8.02 15.3312c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9555-2.4189 2.157-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.9555 2.4189-2.1569 2.4189zm7.9748 0c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9554-2.4189 2.1569-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.946 2.4189-2.1568 2.4189Z"/>',
};
// A mark fills its whole 24 box where an outline icon keeps 2 units clear, so a mark is drawn in a 28 box
// to sit at the same optical size. Its class is solid, not brand: .brand is the header's REM mark. Callers name a
// picture and never say which kind it is.
function icon(name, cls = "") {
  const brand = name.startsWith("brand-");
  return el("span", { class: "icw", "aria-hidden": "true", html: '<svg class="ic' + (brand ? " solid" : "") + (cls ? " " + cls : "")
    + '" viewBox="' + (brand ? "-2 -2 28 28" : "0 0 24 24") + '">' + (ICONS[name] || "") + "</svg>" });
}
// The pictures of the places that are also record categories.
const CATEGORY_ICON = { agents: "agent", devices: "layers", bots: "bot", knowledge: "book", decisions: "scale", principles: "quote", agenda: "calendar", sessions: "terminal",
  opportunities: "activity", works: "doc" };
// The rail (D-132, #2953, #3091, #3604): ONE ordered list of places, each a picture with its word under it, settings
// and you pinned at the foot. On a computer every place is in the rail: nothing sits behind 更多, and a window too
// low for all of them scrolls the list (the owner, 2026-12-01). The order follows use, top to bottom: what he acts
// on, who and what he works with, what the notebook concluded, the machinery (agents, machines, keys, skills), then
// the raw material it was all built from; a hairline parts the groups. Each row is
// [key, picture, name, link, word, group]. The word is the name unless the English name is wider than the cell;
// then the name is one hover away and in the accessible name, which starts with the word you see (WCAG 2.5.3:
// saying "Orgs" finds Orgs · Organisations). The phone sheet reads data-name.
// The logo is Home (owner, 2026-12-11: "首页应该跟我们的 Logo 合成一个，点击 Logo 就是首页"), so the rail's first place
// is the To-do list ("我们的第一个标签应该是 To Do List"), then Bots and Memory.
function homePlace() { return ["today", "house", t("Home"), "#", undefined, 0]; }
function railPlaces(active) {
  return [["open", "list-todo", t("To-do"), "#view=open", undefined, 0],
    ["bots", "bot", t("Bots"), "#view=bots", undefined, 0],
    ["memory", "brain", t("Memory"), "#view=memory", undefined, 0]].filter(([key]) => railHas(key));
}
// Which places show (owner, 2026-12-07, 2026-12-10): Memory and Bots always, Bots' empty state saying how Bots come;
// Home and the To-do list once anything has waited on you (a thread or a task, open or done, so clearing every ask
// keeps them and their empty states).
function railHas(key) {
  if ((key === "today" || key === "open") && connectionTasks().length) return true;
  return key === "today" || key === "open" ? threadEntries().length > 0 : true;
}
// Which place holds a route (#3707): Today is Home, lit on the logo; what waits on you is the To-do list; our Bots
// are Bots; agent sessions are memory like everything else the notebook knows; Keys, devices and agents are
// machinery in Settings and light no place, like search and the skin guide.
const BOT_KEYS = ["bots"], NO_PLACE = ["today", "open", "keys", "devices", "agents", "search", "skin-guide", "connections"];
function railPlace(key) {
  return BOT_KEYS.includes(key) ? "bots" : NO_PLACE.includes(key) ? key : "memory";
}
// Memory and Bots as pages (#3669): what used to be rail places, in the rail's old order, by the rail's old rule:
// People, Organisations, Projects, Knowledge and Skills are always listed, so their empty states stay one click
// away; the categories that came later show once they hold a page. Memory changes closes Memory, as raw material
// closed the rail.
const MEMORY_SECTIONS = [["people", "orgs", "projects"], ["knowledge", "decisions", "principles", "opportunities", "works"], ["skills", "sessions"]];
const HUB_ICON = { people: "users", orgs: "building-2", projects: "folder", skills: "zap" };
const HUB_FILLED = ["decisions", "principles", "opportunities", "works", "sessions"];
function hubLink(c) {
  return el("a", { href: "#c=" + c, class: "hub-link" }, [icon(HUB_ICON[c] || CATEGORY_ICON[c] || "doc"),
    el("span", { class: "hub-name", text: label(c) }), el("span", { class: "hub-n", text: String(inCategory(c).length) })]);
}
function hubPage(title, groups, top = [], tail = []) {
  const sections = groups.map(group => group.filter(c => memoryCategories().includes(c) && (!HUB_FILLED.includes(c) || inCategory(c).length)).map(hubLink))
    .concat(tail.length ? [tail] : []).filter(links => links.length);
  document.getElementById("main").replaceChildren(el("div", { class: "hub" }, [el("h1", { text: title }), ...top,
    ...sections.map(links => el("nav", { class: "hub-section", "aria-label": title }, links))]));
}
function memoryHub() {
  const find = el("input", { type: "search", class: "hub-find control-field", placeholder: t("Search the notebook"), "aria-label": t("Search the notebook") });
  find.onkeydown = event => { if (event.key === "Enter" && find.value.trim()) location.hash = "q=" + encodeURIComponent(find.value.trim()); };
  const graph = el("a", { href: "#view=graph", class: "hub-graph" }, [icon("activity"), el("span", { text: t("Knowledge graph") })]);
  const changes = el("a", { href: "#view=changes", class: "hub-link" }, [icon("activity"), el("span", { class: "hub-name", text: t("Memory changes") })]);
  const recent = weekChanges().slice(0, 3);
  const activity = ["projects", "people"].flatMap(c => [...inCategory(c)].sort(byActivity).slice(0, 2));
  const link = (row, detail) => el("a", {class: "memory-recent", href: href(row)}, [
    el("strong", {text: row.title}), el("span", {text: detail})]);
  const top = [el("div", {class: "hub-top"}, innerWidth <= 860 ? [find, graph] : [graph])];
  if (recent.length) top.push(el("h2", {text: t("Pages updated this week")}),
    ...recent.map(({r, day}) => link(r, day)));
  if (!activity.length && !recent.length && !REM.shared)
    top.push(el("a", {class:"btn-line", href:"#view=connections", text:t("Connect a source to start building memory") + " →"}));
  top.push(changes);
  if (activity.length) top.push(el("h2", {text: t("Recent activity")}),
    ...activity.map(r => link(r, label(r.category))));
  top.push(el("h2", {text: t("Browse memory")}));
  hubPage(t("Memory"), MEMORY_SECTIONS, top);
}
// Each card opens one conversation. Task decisions are shared with To-do.
function botId(r) { return r.path.replace(/\.md$/, ""); }
function botVisibleText(text) {
  return String(text || "").split("\n").map(line => {
    if (line === "1 passage hidden") return t(line);
    if (privacyLevel !== "all" && /[\[［]#?(?:private|personal|sensitive)[\]］]/i.test(line)) return t("1 passage hidden");
    return line;
  }).join("\n");
}
// OpenOnion Design v1.0.0, assets/o.svg and assets/bots. Inline for offline readers.
const BOT_FACES = {
  context_manager: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" data-look="ink" aria-hidden="true"><path fill="var(--portrait-ink)" d="M59 5C59 19 76 19 87 32C100 47 98 70 84 84C69 99 33 100 16 84C-2 67 2 39 22 26C35 18 47 18 54 5Q57 0 59 5Z"/><g transform="translate(56 51) rotate(-7)"><path class="eyes" d="M-12 -7V7M12 -7V7" stroke="var(--portrait-paper)" stroke-width="12" stroke-linecap="round" fill="none"/></g></svg>',
  correspondence: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100"><mask id="solid-bulb" maskUnits="userSpaceOnUse" x="0" y="0" width="100" height="100"><rect width="100" height="100" fill="var(--portrait-paper)"/><g transform="translate(61 48) rotate(-16)"><path d="M-10 -6V6M10 -6V6" fill="none" stroke="var(--portrait-ink)" stroke-width="9" stroke-linecap="round"/></g></mask><path mask="url(#solid-bulb)" d="M56 5C53 24 94 24 94 58C94 81 75 96 48 96C20 96 6 78 6 58C6 26 39 26 49 5Q53 0 56 5Z" fill="var(--portrait-correspondence)"/></svg>',
  product: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100"><mask id="solid-half" maskUnits="userSpaceOnUse" x="0" y="0" width="100" height="100"><rect width="100" height="100" fill="var(--portrait-paper)"/><g transform="translate(58 52) rotate(-10)"><path d="M-10 -6V6M10 -6V6" fill="none" stroke="var(--portrait-ink)" stroke-width="9" stroke-linecap="round"/></g></mask><path mask="url(#solid-half)" d="M41 10Q42 4 48 10C62 27 97 23 97 59C97 81 75 94 49 94S3 81 3 59C3 31 44 25 41 10Z" fill="var(--portrait-product)"/></svg>',
  research: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100"><mask id="solid-sprout" maskUnits="userSpaceOnUse" x="0" y="0" width="100" height="100"><rect width="100" height="100" fill="var(--portrait-paper)"/><g transform="translate(60 51) rotate(-19)"><path d="M-10 -6V6M10 -6V6" fill="none" stroke="var(--portrait-ink)" stroke-width="9" stroke-linecap="round"/></g></mask><path mask="url(#solid-sprout)" d="M44 26Q42 16 28 8Q41 3 50 17Q56 1 72 3Q69 17 56 23C64 31 93 34 93 61C93 82 75 96 50 96S7 82 7 60C7 35 34 32 44 26Z" fill="var(--portrait-research)"/></svg>',
  code: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100"><mask id="solid-shallot" maskUnits="userSpaceOnUse" x="0" y="0" width="100" height="100"><rect width="100" height="100" fill="var(--portrait-paper)"/><g transform="translate(60 48) rotate(-15)"><path d="M-10 -6V6M10 -6V6" fill="none" stroke="var(--portrait-ink)" stroke-width="9" stroke-linecap="round"/></g></mask><path mask="url(#solid-shallot)" d="M37 8Q34 -1 44 5C58 21 90 26 92 57C94 82 75 96 49 96C23 96 7 82 7 59C7 31 44 25 37 8Z" fill="var(--portrait-code)"/></svg>',
  marketing: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100"><mask id="solid-bias" maskUnits="userSpaceOnUse" x="0" y="0" width="100" height="100"><rect width="100" height="100" fill="var(--portrait-paper)"/><g transform="translate(59 46) rotate(-12)"><path d="M-10 -6V6M10 -6V6" fill="none" stroke="var(--portrait-ink)" stroke-width="9" stroke-linecap="round"/></g></mask><path mask="url(#solid-bias)" d="M67 7C55 25 90 24 90 57C90 83 73 97 50 97S10 82 10 58C10 26 39 26 57 6Q72 -3 67 7Z" fill="var(--portrait-marketing)"/></svg>',
  creator_ops: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100"><mask id="solid-pearl" maskUnits="userSpaceOnUse" x="0" y="0" width="100" height="100"><rect width="100" height="100" fill="var(--portrait-paper)"/><g transform="translate(62 49) rotate(-18)"><path d="M-10 -6V6M10 -6V6" fill="none" stroke="var(--portrait-ink)" stroke-width="9" stroke-linecap="round"/></g></mask><path mask="url(#solid-pearl)" d="M45 14Q44 5 49 10C60 20 92 22 94 54C96 79 76 96 51 96C23 96 6 79 6 55C6 27 41 26 45 14Z" fill="var(--portrait-creator)"/></svg>',
};
// An offline SVG image has its own document, so resolve the portrait tokens before encoding it.
function botPortrait(face) {
  const sheet = getComputedStyle(document.documentElement);
  const svg = face.replace(/var\((--portrait-[a-z]+)\)/g, (_, key) => sheet.getPropertyValue(key).trim());
  return "data:image/svg+xml," + encodeURIComponent(svg);
}
function botAvatar(r) {
  const role = r.bot?.role || "custom";
  const face = Object.hasOwn(BOT_FACES, role) && BOT_FACES[role];
  const picture = face ? el("img", {alt: "", src: botPortrait(face)}) : icon(r.bot?.icon || "bot");
  return el("span", {class: "bot-avatar bot-" + role, "aria-hidden": "true"}, [picture]);
}
// The chief of staff first, then the specialists in the packs' order; a Bot of the owner's own making after them.
const BOT_ROLES = ["context_manager", "correspondence", "research", "product", "code", "marketing", "creator_ops"];
function botOrder(r) { const i = BOT_ROLES.indexOf(r.bot?.role); return i < 0 ? BOT_ROLES.length : i; }
function botsHub() {
  const bots = [...inCategory("bots")].sort((a, b) => botOrder(a) - botOrder(b) || a.title.localeCompare(b.title));
  const main = document.getElementById("main");
  if (!bots.length) {
    const make = el("button", { type: "button", class: "btn-act", "data-action": "", text: t("Create the default Bots") });
    make.onclick = async () => {
      make.disabled = true; make.textContent = t("Creating…");
      const reply = await hostPost("/rem/bots", { action: "provision" });
      if (reply.ok) botsArrive(); else { make.disabled = false; make.textContent = reply.error || t("Could not do that. Try again."); }
    };
    main.replaceChildren(el("div", { class: "hub bots" }, [el("h1", { text: t("Bots") }), el("div", { class: "bots-empty" }, [
      el("p", { text: t("No Bots yet. REM creates them on its first pass: a chief of staff and four specialists.") }),
      liveHere() ? make : el("p", { class: "bots-how" }, [t("To create them now:") + " ", el("code", { text: "co rem bots provision" })])])]));
    return;
  }
  main.replaceChildren(botHome(bots[0], true));
}
const botNarrow = globalThis.matchMedia?.("(max-width: 860px)");
botNarrow?.addEventListener?.("change", () => {
  if (document.querySelector("#main > .bot-page.bots")) botsHub();
});
// The cards are written at once; the page shows them when the Host has rebuilt it with them (as_of moves on).
function botsArrive(tries = 0) {
  setTimeout(async () => {
    const latest = await readVersion();
    if (latest?.as_of && latest.as_of !== REM.as_of && !latest.building || tries > 30) reloadOnto(); else botsArrive(tries + 1);
  }, 1500);
}
const BOT_JOB = {
  context_manager: "Organise tasks and follow up", correspondence: "Draft replies and arrange meetings",
  research: "Compare sources and check facts", product: "Turn feedback into product decisions",
  code: "Review code and investigate bugs"
};
function botTitle(r) {
  const [name, role] = r.title.split(" · ");
  return uiLanguage !== "zh" && role && /[\u4e00-\u9fff]/.test(name) ? role : name;
}
function botCard(r) {
  const waiting = privacyLevel !== "public" && !REM.shared && REM.task_questions?.find(q => q.session && q.bot === botId(r));
  const line = botVisibleText(waiting?.question || waiting?.title || r.bot?.last) || t(BOT_JOB[r.bot?.role] || "Ready");
  const when = r.bot?.at && new Date(r.bot.at * 1000).toISOString();
  const status = r.bot?.status || "active";
  return el("li", { class: "bot-card" + (status === "active" ? "" : " " + status) }, [
    el("a", { href: "#r=" + encodeURIComponent(r.path), class: "bot-row" }, [botAvatar(r),
      el("span", { class: "bot-text" }, [el("span", { class: "bot-name", text: botTitle(r) }), el("span", { class: "bot-line", text: line })]),
      !waiting && r.bot?.running ? el("span", {class: "bot-running", text: t("Running")}) : null,
      waiting ? el("span", {class: "bot-waiting", text: t("Needs you")}) : null,
      when ? el("time", { class: "bot-when", datetime: when, title: when, text: botTime(when) }) : null].filter(Boolean))]);
}
function botTime(at) {
  const date = new Date(at);
  return date.toDateString() === new Date().toDateString()
    ? date.toLocaleTimeString(uiLocale(), {hour: "2-digit", minute: "2-digit"})
    : date.toLocaleDateString(uiLocale(), {month: "short", day: "numeric"});
}
function botSettings(r) {
  const harness = el("select", {disabled: !liveHere()}, [
    el("option", {value: "codex", text: "Codex"}), el("option", {value: "claude-code", text: "Claude Code"})]);
  harness.value = r.bot.harness === "claude" ? "claude-code" : r.bot.harness || "codex";
  const local = REM.bot_device || "";
  const label = address => {
    const title = inCategory("devices").find(d => d.path === "devices/peer-" + address.slice(2) + ".md")?.title;
    return (title && !title.startsWith("Paired device 0x") ? title : t("Paired device")) + " · …" + address.slice(-6);
  };
  const device = el("select", {disabled: !liveHere()}, [
    el("option", {value: local, text: t("This computer"), title: local.split("/").pop()}),
    ...(liveHere() ? REM.bot_peers || [] : []).map(address =>
      el("option", {value: address, text: label(address)})),
    ...(liveHere() ? inCategory("devices") : []).filter(d =>
      !(REM.bot_peers || []).some(peer => d.path === "devices/peer-" + peer.slice(2) + ".md") &&
      d.path.replace(/(?:\.policy)?\.md$/, "") !== local)
      .map(d => el("option", {value: d.path, disabled: true, text: d.title + " · " + t("Host unavailable")}))
  ]);
  if (r.bot.device && liveHere()) {
    if (![...device.options].some(option => option.value === r.bot.device)) {
      device.append(el("option", {value: r.bot.device, disabled: true, text: t("Host unavailable") + " · …" + r.bot.device.slice(-6)}));
    }
    device.value = r.bot.device;
  }
  const field = key => el("input", {type: "text", value: r.bot[key] || "", placeholder: t("Harness default"), disabled: !liveHere()});
  const provider = field("provider"), model = field("model");
  const status = el("span", {role: "status"});
  const save = el("button", {type: "button", class: "btn-quiet", text: t("Save")});
  const updateSave = () => { save.disabled = !!device.selectedOptions[0]?.disabled; };
  device.onchange = updateSave;
  updateSave();
  save.onclick = async () => {
    save.disabled = true;
    const settings = {device: device.value, harness: harness.value, provider: provider.value.trim(), model: model.value.trim()};
    const reply = await hostPost("/rem/bots", {action: "configure", bot: botId(r), ...settings});
    if (reply.ok) Object.assign(r.bot, settings);
    status.textContent = reply.ok ? t("Saved") : reply.error || t(HOST_LOST_WORDS);
    updateSave();
  };
  return el("details", {class: "bot-settings"}, [el("summary", {text: t("Settings")}),
    ...[["Device", device], ["Harness", harness], ["Provider", provider], ["Model", model]].map(([label, control]) =>
      el("label", {}, [t(label), control])), liveHere() && save, status]);
}
// A Bot's page is its session (#3726 D8, owner 2026-12-12: «这个 BOT 它就是一个 session……跟 Grok bot 或者 ORCA 类似的那种
// 结构»): the Bots on the left as Orca lists them, this Bot's conversation on the right as Grok shows one — the owner's
// words in a bubble, the Bot's in plain text, the composer pinned below. Read and sent on the owner's Host.
function botHome(r, hub = false) {
  const name = botTitle(r), others = [...inCategory("bots")].sort((a, b) => botOrder(a) - botOrder(b) || a.title.localeCompare(b.title));
  const listOnly = hub && botNarrow?.matches;
  const rows = others.map(bot => {
    const card = botCard(bot);
    if (bot.bot?.role === "context_manager") card.classList.add("bot-lead");
    if (!listOnly && bot.path === r.path) card.querySelector(".bot-row").setAttribute("aria-current", "page");
    return card;
  });
  const side = el("nav", {class: "bot-side", "aria-label": t("Bots")}, [el("ul", {class: "bot-cards"}, rows), botSearch(rows)]);
  return el("div", {class: hub ? "bot-page bots" : "bot-page"}, [side, listOnly ? null : botChat(r, name)]);
}
function botSearch(rows) {
  const field = el("input", {type: "search", placeholder: t("Search Bots"), "aria-label": t("Search Bots")});
  const empty = el("p", {class: "bot-note", role: "status", hidden: true, text: t("No matching Bots")});
  field.oninput = () => {
    const term = field.value.trim().toLocaleLowerCase();
    for (const row of rows) row.hidden = !row.textContent.toLocaleLowerCase().includes(term);
    empty.hidden = rows.some(row => !row.hidden);
  };
  return el("div", {class: "bot-filter"}, [empty, el("label", {class: "bot-search"}, [icon("search"), field])]);
}
function botChat(r, name) {
  const talks = liveHere() || botRemote();
  const log = el("ol", {class: "bot-log", "aria-live": "polite"},
    talks ? [] : [botEmpty(name, t("Talking to a Bot happens in REM on your Mac or from your paired phone."))]);
  // Grok Bot's way (#3726 D9.4): the Bot's name opens its profile — who it is, what it runs on, its job and memory.
  const panel = el("div", {class: "bot-panel", id: "bot-profile", hidden: true}, [botSettings(r),
    el("details", {}, [el("summary", {text: t("Job")}), el("div", {class: "note", html: markdown(r.text, r.path)})]),
    botMemory(r), botTasks(r)].filter(Boolean));
  const who = el("button", {type: "button", class: "bot-who", "aria-expanded": "false", "aria-controls": "bot-profile",
    title: t("Profile")}, [el("h1", {text: name}), el("span", {class: "bot-sub", text: name === r.title.split(" · ")[1] ? "" : r.title.split(" · ")[1] || ""})]);
  who.onclick = () => { panel.hidden = !panel.hidden; who.setAttribute("aria-expanded", String(!panel.hidden)); };
  const face = el("span", {class: "bot-face" + (r.bot?.running ? " working" : "")}, [botAvatar(r)]);
  const gear = el("button", {type: "button", class: "ibtn", title: t("Bot settings"), "aria-label": t("Bot settings")}, [icon("settings")]);
  gear.onclick = () => {
    if (!panel.hidden && panel.querySelector(".bot-settings").open) return who.click();
    if (panel.hidden) who.click();
    panel.querySelector(".bot-settings").open = true;
    panel.querySelector("select").focus();
  };
  const head = el("header", {class: "bot-head"}, [el("a", {href: "#view=bots", class: "bot-back", "aria-label": t("Bots")}, [icon("arrow-left")]),
    face, who, gear]);
  const chat = el("section", {class: "bot-chat", "aria-label": name}, [head, panel, log, botComposer(r, name, log)]);
  log.bot = botId(r);
  chat.botRefresh = () => botRefresh(r, name, log);
  if (liveHere()) chat.botRefresh();
  else if (botRemote()) botFollow(botId(r), view => botDraw(name, log, view));
  return chat;
}
function botTasks(r) {
  const work = (REM.bot_work?.[r.path] || []).filter(task => task.state !== "done");
  return work.length ? el("section", {}, [el("h2", {text: t("Open tasks")}), el("ul", {}, work.map(task => el("li", {}, [
    el("a", {href: "#view=open&task=" + encodeURIComponent(task.id), text: botVisibleText(task.title)})])))]) : null;
}
// What the Bot remembers, numbered as `co rem bots memory` numbers it; the owner drops a line or adds one here.
function botMemory(r) {
  const list = el("ol", {class: "bot-memory"}), memory = r.bot?.memory || [];
  const draw = items => list.replaceChildren(...(items.length ? items.map((m, i) => el("li", {}, [
    el("span", {text: m.text}), liveHere() ? botForget(r, i + 1, draw) : null])) : [el("li", {class: "bot-note", text: t("Nothing remembered yet.")})]));
  draw(memory);
  const add = el("input", {type: "text", class: "bot-remember", placeholder: t("Remember…"), "aria-label": t("Remember…")});
  add.onkeydown = async event => {
    if (event.key !== "Enter" || !add.value.trim()) return;
    const reply = await hostPost("/rem/bots", {action: "remember", bot: botId(r), text: add.value.trim()});
    if (reply.ok) { add.value = ""; r.bot.memory = reply.memory; draw(reply.memory); }
  };
  return el("section", {class: "bot-memory-wrap"}, [el("h2", {text: t("Memory")}), list, liveHere() ? add : null]);
}
function botForget(r, number, draw) {
  const drop = el("button", {type: "button", class: "btn-quiet", text: t("Forget")});
  drop.onclick = async () => {
    const reply = await hostPost("/rem/bots", {action: "forget", bot: botId(r), number});
    if (reply.ok) { r.bot.memory = reply.memory; draw(reply.memory); }
  };
  return drop;
}
function botEmpty(name, line) {
  return el("li", {class: "bot-empty"}, [el("p", {class: "bot-ask", text: t("{bot} · What should I do today?", {bot: name})}),
    line ? el("p", {class: "bot-note", text: line}) : null].filter(Boolean));
}
// One read of the session; while the Bot works, read again until its reply lands.
async function botRefresh(r, name, log) {
  if (log.botBusy) return;
  log.botBusy = true;
  const view = await hostPost("/rem/bots", {action: "session", bot: botId(r)});
  log.botBusy = false;
  if (!view.ok) { log.replaceChildren(el("li", {class: "bot-note", text: view.error || t(HOST_LOST_WORDS)})); return; }
  const waiting = view.running || !view.failed && log.botSentAt && Date.now() - log.botSentAt < 120000 && botReplies(view) <= log.botRepliesBefore;
  if (view.questions) {
    log.questions = view.questions.map(q => ({...q, bot:botId(r)}));
    // A Bot can also author a To-do without a session. Opening chat must leave those questions alone.
    REM.task_questions = [...(REM.task_questions || []).filter(q => !q.session || q.bot !== botId(r)), ...log.questions];
    const current = log.closest(".bot-page")?.querySelector(".bot-side [aria-current]");
    if (current) {
      const row = botCard({...r, bot:{...r.bot, running:view.running}}).querySelector(".bot-row");
      current.replaceChildren(...row.childNodes);
      current.closest(".bot-side").querySelector(".bot-search input").oninput();
    }
    log.closest(".bot-chat")?.querySelector(".bot-face")?.classList.toggle("working", !!view.running && !log.questions.length);
  }
  if (log.pending && !view.messages.slice(log.before).some(m => m.role === "user" && m.text === log.pending)) {
    view.messages.push({role: "user", text: log.pending});
  } else log.pending = "";
  botDraw(name, log, {...view, running: waiting});
  if (waiting && document.contains(log)) setTimeout(() => botRefresh(r, name, log), 1500);
  else log.botSentAt = 0;
}
function botDraw(name, log, view) {
  const items = view.messages.map(m => botMessage({...m, text:botVisibleText(m.text)}));
  if (!items.length && !view.running && !log.questions?.length) {
    items.push(botEmpty(name));
    if (liveHere() && privacyLevel !== "public") {
      const picks = threadEntries().filter(e => waitingOnYou(e) && !e.t?.quiet && !todayRow(e)?.quiet && !handed(rowTask(e))
        && todayRow(e)?.recommended_bot === log.bot && !todayRow(e).closed).slice(0, 3);
      for (const entry of picks) {
        const status = el("span", {role: "status"});
        const button = el("button", {type: "button", class: "btn-line", text: waitingTitle(entry)});
        button.onclick = () => {
          button.disabled = true;
          handOver(entry, log.bot, render, null, status);
        };
        items.push(el("li", {}, [button, status]));
      }
    }
  }
  if (view.running) items.push(el("li", {class: "bot-msg bot-thinking", role: "status", text: t("{bot} is working…", {bot: name})}));
  else if (view.failed) items.push(el("li", {class:"bot-note", role:"alert", text:t("Check the selected Host before retrying.")}));
  else if (!log.questions?.length) items.push(botStepsLine(view.steps));
  const review = log.querySelector(".mail-review");
  if (log.querySelector(".mail-review[data-dirty], .mail-review:disabled, .mail-review:focus-within")) return;
  for (const card of privacyLevel === "public" ? [] : log.questions || []) {
    items.push(taskQuestionRow(card, {answered: () => log.closest(".bot-chat")?.botRefresh()}));
  }
  if (liveHere() && privacyLevel !== "public" && REM.drafts?.length) {
    const seen = new Set((log.questions || []).map(q => q.draft?.id));
    for (const entry of threadEntries()) {
      if (rowTask(entry)?.bot !== log.bot || todayRow(entry)?.closed) continue;
      const draft = threadDraft(entry);
      if (editableMail(draft) && !seen.has(draft.id)) {
        seen.add(draft.id);
        items.push(el("li", {class:"task-question"}, [mailReview(draft)]));
      }
    }
  }
  const position = log.scrollTop;
  log.replaceChildren(...items.filter(Boolean));
  const first = log.querySelector(".mail-review");
  if (!first) log.scrollTop = log.scrollHeight;
  else if (first.restoreScroll != null) log.scrollTop = first.restoreScroll;
  else if (review) log.scrollTop = position;
  else first.closest("li").scrollIntoView({block:"start"});
}
// On the remote link the reader is a sandboxed frame in O Chat: O Chat holds the Bot's session with its own chat
// hook (the same send and receive as its chat page) and posts each change here; the reader posts what the owner types.
function botRemote() { return !!REM.page_query && typeof parent !== "undefined" && parent !== window; }
let botFollowing = null;
function botFollow(bot, draw) {
  if (!botFollowing) window.addEventListener("message", event => {
    const view = event.data;
    if (event.source === parent && view?.type === "oo-rem-bot-view" && view.bot === botFollowing?.bot) botFollowing.draw(view);
  });
  botFollowing = {bot, draw};
  parent.postMessage({type: "oo-rem-bot", bot}, "*");
}
function botReplies(view) { return view.messages.filter(m => m.role === "assistant").length; }
function botMessage(m) {
  const match = m.role === "user" && /^Task (t-[A-Z0-9]{26})\n\n/.exec(m.text);
  if (match) {
    const task = Object.values(REM.bot_work || {}).flat().find(row => row.id === match[1]);
    const title = task ? botVisibleText(task.title) : t("View task");
    return el("li", {class: "bot-msg mine"}, [el("a", {href: "#view=open&task=" + match[1], text: title})]);
  }
  return m.role === "user" ? el("li", {class: "bot-msg mine"}, [el("p", {text: m.text})])
    : el("li", {class: "bot-msg"}, [el("div", {class: "note", html: markdown(m.text, "")})]);
}
function botStepsLine(steps) {
  const done = (steps || []).filter(step => step.status === "completed").length;
  return done ? el("li", {class: "bot-steps", text: t(done === 1 ? "Worked through 1 run" : "Worked through {n} runs", {n: done})}) : null;
}
// Keep unfinished messages in this tab only. Never surface the owner's draft in public mode.
const botDrafts = new Map();
const botSending = new Map();
function botComposer(r, name, log) {
  const key = botId(r);
  const privateChat = privacyLevel !== "public" && !REM.shared;
  const box = el("textarea", {rows: 1, class: "bot-input", placeholder: t("Message {bot}", {bot: name}), "aria-label": t("Message {bot}", {bot: name}),
    disabled: !liveHere() && !botRemote()});
  const go = el("button", {type: "button", class: "bot-send", "aria-label": t("Send"), title: t("Send"), disabled: true}, [icon("arrow-up")]);
  const status = el("p", {class: "bot-note", role: "status"});
  box.oninput = () => {
    if (privateChat) {
      if (box.value) botDrafts.set(key, box.value);
      else botDrafts.delete(key);
    }
    go.disabled = box.disabled || !box.value.trim();
    box.style.height = "auto";
    box.style.height = Math.min(box.scrollHeight, 200) + "px";
  };
  if (privateChat && botDrafts.has(key)) {
    box.value = botDrafts.get(key);
    go.disabled = box.disabled || !box.value.trim();
    requestAnimationFrame(() => { if (box.isConnected) box.oninput(); });
  }
  // Navigation rebuilds the editor. Rejoin the original send without posting it twice.
  if (privateChat && botSending.has(key)) {
    box.disabled = go.disabled = true;
    botSending.get(key).then(reply => {
      if (!box.isConnected) return;
      box.disabled = false;
      if (!reply.ok || reply.sent === false) status.textContent = reply.error || t("Message not sent. Try again.");
      else { box.value = ""; botRefresh(r, name, log); }
      box.oninput();
    });
  }
  box.onkeydown = event => { if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); if (!go.disabled) go.click(); } };
  go.onclick = async () => {
    const text = box.value.trim();
    go.disabled = box.disabled = true;
    status.textContent = "";
    log.botRepliesBefore = log.querySelectorAll(".bot-msg:not(.mine):not(.bot-thinking)").length;
    log.querySelector(".bot-empty")?.remove();
    log.append(botMessage({role: "user", text}), el("li", {class: "bot-msg bot-thinking", role: "status", text: t("{bot} is working…", {bot: name})}));
    if (botRemote()) {
      parent.postMessage({type: "oo-rem-bot-say", bot: botId(r), text}, "*");
      box.value = ""; box.disabled = false; box.oninput();
      return;
    }
    // Only the question card can bind a reply to a Task, even if the message matches an option.
    const sending = hostPost("/rem/bots", {action: "say", bot: key, text});
    if (privateChat) botSending.set(key, sending);
    const reply = await sending;
    if (privateChat) botSending.delete(key);
    box.disabled = false;
    if (!reply.ok || reply.sent === false) {
      log.querySelector(".bot-thinking")?.remove();
      log.lastElementChild?.remove();
      status.textContent = reply.error || t("Message not sent. Try again.");
      go.disabled = false;
      return;
    }
    log.pending = text;
    log.before = Math.max(0, log.querySelectorAll(".bot-msg:not(.bot-thinking)").length - 1);
    box.value = ""; box.oninput();
    if (!box.isConnected) return;
    log.botSentAt = Date.now();
    botRefresh(r, name, log);
  };
  return el("div", {class: "bot-compose"}, [el("div", {class: "bot-pill"}, [box, go]), status]);
}
Object.assign(UI.zh, {
  "Discard local edits": "放弃本地修改", "Discard edits and reload": "放弃修改并重新加载",
  "Draft changed. Copy your edits before reopening the latest version.": "草稿已更新。请先复制你的修改，再打开最新版本。",
  "Confirm send": "确认发送", "Waiting for Outlook to confirm sending.": "等待 Outlook 确认发送。",
  "Undo is available for 10 minutes.": "10 分钟内可以撤销。", "Sends immediately. Cannot undo.": "立即发送，无法撤销。",
  "Search Bots": "搜索助手", "No matching Bots": "没有找到匹配的助手",
  "Needs you": "等你处理", "Last read": "上次读取", "{n} verified": "已验证 {n} 项", "From": "发件人", "To": "收件人", "Cc": "抄送", "Bcc": "密送",
  "Subject": "主题", "Attachments": "附件", "Original attachments": "原邮件附件", "Clear Cc": "清空抄送",
  "Send to {count} recipients?": "发送给以下 {count} 位收件人？", "{count} recipients": "共 {count} 位收件人",
  "No file attached. Send anyway?": "正文提到了附件，但还没有添加。仍要发送吗？",
  "Attachments exceed 3 MB": "附件总大小超过 3 MB", "Draft unavailable": "草稿暂不可用", "Reply body": "正文",
  "{agent} · 1 handoff": "{agent} · 1 项委派", "{agent} · {n} handoffs": "{agent} · {n} 项委派",
  "Requesting handoff to {bot}": "正在请求{bot}接手", "{bot} needs your answer": "{bot}等你回答",
  "Connect a source to start building memory": "连接数据源，开始积累记忆",
  "This computer": "本机", "Device": "运行设备", "Harness": "执行工具", "Bot settings": "助手设置",
  "Paired device": "已配对设备", "Check the selected Host before retrying.": "请确认所选设备的运行服务后再重试。",
  "Host unavailable": "尚未连接运行服务", "Harness default": "使用执行工具默认值", "Save": "保存",
  "Knowledge graph": "知识图谱", "Recent activity": "最近动态", "Browse memory": "浏览记忆",
  "Pages updated this week": "本周更新的页面", "View task": "查看任务", "Message not sent. Try again.": "消息未发出，请重试。",
  "Organise tasks and follow up": "整理待办，跟进进度", "Draft replies and arrange meetings": "起草回复，协调会议",
  "Compare sources and check facts": "比较方案，核对来源", "Turn feedback into product decisions": "整理反馈，梳理产品需求",
  "Review code and investigate bugs": "审查代码，排查问题",
  "Handed to {bot}": "已交给{bot}", "Queued for {bot}": "等待{bot}接手", "Running": "运行中", "Role and notes": "职责和备注", "Runtime": "运行环境",
  "Provider": "服务提供方", "Model": "模型", "Open tasks": "未完成的任务", "Send": "发送", "Message {bot}": "给{bot}发消息",
  "{bot} is working…": "{bot}正在处理…", "{bot} · What should I do today?": "{bot} · 今天要我做什么？", "Worked through 1 run": "做完了 1 轮",
  "Worked through {n} runs": "做完了 {n} 轮", "Talking to a Bot happens in REM on your Mac or from your paired phone.": "在 Mac 上的 REM 或已配对的手机里和 Bot 对话。",
  "Job": "职责", "Memory": "记忆", "Remember…": "记住一件事…", "Forget": "忘掉", "Nothing remembered yet.": "还没有记住任何事。", "Profile": "资料"});
function railCell(tag, attrs, picture, name, word = name, badge = null) {
  const spoken = name.startsWith(word) ? name : word + " · " + name;
  return el(tag, { ...attrs, "aria-label": spoken, "data-name": name, ...(word === name ? {} : { title: name }) },
    [icon(picture), el("span", { class: "w", "aria-hidden": "true", text: word }), badge]);
}
// 更多 holds the places the rail had no room for, in the rail's order; with none it is not there at all.
function railMore(rest, active) {
  const current = key => active === key ? { "aria-current": "page" } : {};
  const menu = el("div", { class: "menu rail-more", id: "rail-more", hidden: "" },
    rest.map(([key, picture, name, link]) => el("a", { href: link, class: "mi" + (active === key ? " active" : ""), ...current(key) }, [icon(picture), el("span", { text: name })])));
  const on = rest.some(([key]) => key === active);
  const button = railCell("button", { type: "button", class: "nav more" + (on ? " active" : ""), "aria-expanded": "false", "aria-controls": "rail-more",
    ...(rest.length ? {} : { hidden: "" }) }, "ellipsis", t("More"));
  button.onclick = event => {
    event.stopPropagation();
    menu.hidden = !menu.hidden;
    button.setAttribute("aria-expanded", String(!menu.hidden));
    if (!menu.hidden) placeBeside(menu, button);
  };
  return [button, menu];
}
// 更多 opens from where its button is now: its foot level with the button's, growing upward, and never above
// the window's top edge; its height is capped by the window in CSS.
function placeBeside(menu, button) {
  const foot = innerHeight - button.getBoundingClientRect().bottom;
  menu.style.bottom = Math.max(8, Math.min(foot, innerHeight - 8 - menu.offsetHeight)) + "px";
}
// Nothing folds (#3604): every place is a cell of the rail, on a computer as in the phone's sheet. 更多 stays in
// the markup, hidden and empty, because the phone's tab bar and older links still look for it.
function fitRail() {
  const nav = document.getElementById("nav");
  const target = document.activeElement?.closest("#nav .nav") || nav.querySelector('[aria-current="page"]');
  const scroller = matchMedia("(max-width: 640px)").matches ? nav.parentElement : nav;
  // Scroll the rail itself. scrollIntoView() on a link also moves the browser's starting point for Tab.
  if (target && scroller.scrollHeight > scroller.clientHeight) {
    const cell = target.getBoundingClientRect(), bounds = scroller.getBoundingClientRect();
    if (cell.top < bounds.top) scroller.scrollTop += cell.top - bounds.top;
    else if (cell.bottom > bounds.bottom) scroller.scrollTop += cell.bottom - bounds.bottom;
  }
}
function renderRail(routeKey) {
  // Activity and review are reached from Memory changes.
  const active = railPlace(["activity", "reviews", "logs", "notes"].includes(routeKey) ? "changes" : routeKey);
  const nav = document.getElementById("nav"), places = railPlaces(active);
  const mine = threadCounts().mine;
  const ownerOpen = REM.owner && route().record === REM.owner;
  const cells = places.map(([key, picture, name, link, word, group], i) => {
    const current = active === key && !ownerOpen;
    return railCell("a", { href: link, class: "nav" + (current ? " active" : "") + (i && group !== places[i - 1][5] ? " group" : ""),
      ...(current ? { "aria-current": "page" } : {}) }, picture, name, word,
      key === "open" && mine ? el("span", { class: "n waiting", text: String(mine) }) : null);
  });
  // The mark is Home and is lit there; with no Home yet, it opens Memory, the place that is always there.
  const brand = document.querySelector(".rail .brand"), home = railHas("today");
  brand?.setAttribute("href", home ? "#" : "#view=memory");
  if (home && active === "today" && !ownerOpen) brand?.setAttribute("aria-current", "page");
  else brand?.removeAttribute("aria-current");
  nav.replaceChildren(...cells, ...railMore([], active));
  fitRail();
  renderRailEnd(ownerOpen, ["skin-guide", "connections"].includes(routeKey));
  // The phone has no rail mark, so its tab bar names Home first.
  renderTabbar(ownerOpen ? "owner" : active, (railHas("today") ? [homePlace()] : []).concat(places).slice(0, 4), mine);
  renderLangToggle();
  renderPrivacyControl();
  renderDisplayMenu();
  renderSettings();
  const ownerPage = byPath(REM.owner);
  document.getElementById("brand-sub").textContent = ownerPage ? t("{name}'s memory", { name: ownerPage.title.split(/\s+/)[0] }) : (REM.root || "").split("/").filter(Boolean).slice(-1).join("");
}
function renderRailEnd(ownerOpen, skinGuideOpen) {
  const end = document.getElementById("rail-end"), owner = REM.owner && byPath(REM.owner);
  const settings = railCell("button", { type: "button", class: "nav settings-open" + (skinGuideOpen ? " active" : ""),
    "aria-current": skinGuideOpen ? "location" : null, "aria-controls": "settings", "aria-haspopup": "dialog" }, "settings", t("Settings"));
  settings.onclick = openSettings;
  // Your face is its own picture and has no word under it, so its name shows beside it on hover and on keyboard
  // focus; fixed, so a rail that scrolls does not clip it.
  const you = owner && t("You") + " · " + owner.title;
  const link = owner && el("a", { href: href(owner), class: "nav you" + (ownerOpen ? " active" : ""),
    "aria-current": ownerOpen ? "page" : null, "aria-label": you, "data-name": you },
    [face(owner.title, "s"), el("span", { class: "you-name", "aria-hidden": "true", text: you })]);
  // Placed from the face when it shows, as 更多 is from its button (placeBeside).
  if (link) link.onfocus = link.onmouseenter = () => { const box = link.getBoundingClientRect(); link.lastChild.style.top = box.top + box.height / 2 + "px"; };
  // A notebook with no owner page yet has no face: handing replaceChildren `undefined` printed the word.
  end.replaceChildren(...[settings, link].filter(Boolean));
}
// Phone (D-123): the rail and the ⌘K bar give way to a floating tab bar: 今天 · 等你 · 人物 · 搜索 · 更多.
function renderTabbar(active, places, mine) {
  const bar = document.getElementById("tabbar"), toggle = bar.querySelector(".nav-toggle");
  const tabs = places.map(([key, picture, name, link]) => el("a", {
    href: link, class: "tab" + (active === key ? " active" : ""), "aria-current": active === key ? "page" : null,
    "aria-label": key === "open" && mine ? name + " · " + mine : name
  }, [icon(picture), key === "open" && mine ? el("span", { class: "n", text: String(mine) }) : null, el("span", { text: name })]));
  const search = el("button", { type: "button", class: "tab tab-search", "aria-current": active === "search" ? "location" : null }, [icon("search"), el("span", { text: t("Search") })]);
  search.onclick = () => { document.body.classList.add("searching"); document.getElementById("q").focus(); };
  const close = dismissControl("ibtn", { existing: document.querySelector(".rail-dismiss") });
  close.onclick = () => { closeNav(); toggle.focus(); };
  bar.setAttribute("aria-label", t("Tabs"));
  toggle.replaceChildren(icon("ellipsis"), el("span", { text: t("More") }));
  toggle.classList.add("tab");
  if (active === "search" || places.some(([key]) => key === active)) toggle.removeAttribute("aria-current");
  else toggle.setAttribute("aria-current", "location");
  bar.replaceChildren(...tabs, search, toggle);
}
// Keys, devices and agents are machinery (#3669, #3707): Settings holds the way to them, the rail does not. Agents
// get a row once they have a page; keys and devices always, so their empty pages stay one step away.
function machineryLink(c, picture) {
  const link = el("a", { href: "#c=" + c, class: "settings-keys" }, [icon(picture), el("span", { text: label(c) }), icon("right")]);
  link.onclick = () => { document.getElementById("settings").close(); closeNav(); };
  return link;
}
function keysLink() {
  const rows = [["keys", "key"], ["devices", "layers"], ["agents", "agent"]]
    .filter(([c]) => c !== "agents" || memoryCategories().includes(c) && inCategory(c).length);
  return el("div", { class: "settings-keys-row" }, rows.map(([c, picture]) => machineryLink(c, picture)));
}
function openSettings() {
  askTranslateStatus();
  refreshConnections();
  const sheet = document.getElementById("settings");
  if (!sheet.open) {
    const advanced = sheet.querySelector(".settings-advanced");
    if (advanced) advanced.open = false;
    sheet.showModal();
  }
}
// Settings replaces the radio groups after a choice. The click handlers restore focus on the new selection.
function settingsRadioKeys(event, columns = 1) {
  const step = { ArrowRight: 1, ArrowDown: columns, ArrowLeft: -1, ArrowUp: -columns }[event.key];
  if (!step) return;
  const radios = [...event.currentTarget.children];
  const index = radios.indexOf(event.target);
  if (index < 0) return;
  event.preventDefault();
  radios[(index + step + radios.length) % radios.length].click();
}
// Settings (D-123): one sheet for language, theme, motion, labelled passages, the notebook's languages,
// REM's state and the release. #rendered-at stays in the page so a failed rebuild can say so.
function renderSettings() {
  const s = REM.status || {}, foot = document.getElementById("foot"), current = document.documentElement.dataset.theme || "auto";
  document.getElementById("settings-title").textContent = t("Settings");
  const close = dismissControl("ibtn", { existing: document.querySelector("#settings .settings-close") });
  close.onclick = () => document.getElementById("settings").close();
  const themeSwitch = el("div", { class: "theme-switch n3-seg", role: "radiogroup", "aria-label": t("Theme") });
  themeSwitch.onkeydown = settingsRadioKeys;
  for (const mode of ["auto", "light", "dark"]) {
    const btn = el("button", { class: "theme-btn control-choice" + (current === mode ? " active" : ""), type: "button", role: "radio",
      tabindex: current === mode ? "0" : "-1", "aria-checked": String(current === mode), text: t(mode[0].toUpperCase() + mode.slice(1)), title: t(mode + " theme") });
    btn.onclick = () => {
      setTheme(mode);
      document.querySelector('#settings .theme-switch:not(.skin-switch) [aria-checked="true"]').focus({ preventScroll: true });
    };
    themeSwitch.appendChild(btn);
  }
  const [currentSkin, currentSkinName] = REM_SKINS.find(([id]) => id === document.documentElement.dataset.skin) || REM_SKINS[0];
  const skinSwitch = el("div", { class: "skin-switch theme-switch n3-seg", role: "radiogroup", "aria-label": t("Skin") });
  skinSwitch.onkeydown = event => settingsRadioKeys(event, 2);
  for (const [skinKey, skinName] of REM_SKINS) {
    const selected = currentSkin === skinKey;
    const swatch = el("span", { class: "settings-skin-swatch", "data-skin": skinKey, "data-theme": current, "aria-hidden": "true" });
    const btn = el("button", { class: "theme-btn control-choice" + (selected ? " active" : ""), type: "button", role: "radio",
      tabindex: selected ? "0" : "-1", "aria-checked": String(selected), "aria-label": t(skinName), title: t(skinName + " skin") },
      [swatch, el("span", {}, [t(skinName), selected ? el("small", { class: "skin-selected", text: t("Selected") }) : null])]);
    btn.onclick = () => {
      setSkin(skinKey);
      document.querySelector('#settings .skin-switch [aria-checked="true"]').focus({ preventScroll: true });
    };
    skinSwitch.appendChild(btn);
  }
  const languageSwitch = el("div", { class: "language-switch n3-seg", role: "group", "aria-label": t("Interface language") });
  for (const [tag, name] of [["en", "EN"], ["zh", "中文"]]) {
    const button = el("button", { type: "button", class: "theme-btn control-choice" + (uiLanguage === tag ? " active" : ""),
      "aria-pressed": String(uiLanguage === tag), lang: tag, text: name });
    button.onclick = () => setInterfaceLanguage(tag);
    languageSwitch.appendChild(button);
  }
  const calm = document.documentElement.classList.contains("calm");
  const motion = el("button", { id: "calm-toggle", class: "switch", type: "button", role: "switch", "aria-checked": String(calm), "aria-label": t("Reduce motion") });
  motion.onclick = toggleCalm;
  const asOf = calendarDay(REM.as_of) === calendarDay(new Date().toISOString()) ? fmtTime(REM.as_of).split(" · ").pop() : fmtTime(REM.as_of);
  const words = remStateWords(s);
  const translating = translateAll();
  const row = (title, control, note) => el("div", { class: "set-row" }, [el("div", {}, [el("div", { class: "set-k", text: t(title) }), note ? el("div", { class: "set-note", text: note }) : null]), control]);
  const skinRow = row("Skin", skinSwitch);
  const guideWasFocused = document.activeElement?.matches(".settings-skin-guide");
  const guide = el("a", { class: "settings-skin-guide", href: "#view=skin-guide",
    text: t("{skin} design guide", { skin: t(currentSkinName) }) });
  guide.append(icon("right"));
  guide.onclick = event => {
    if (!plainLinkClick(event)) return;
    document.getElementById("settings").close();
    closeNav();
    const focusTitle = () => document.getElementById("guide-title")?.focus();
    if (location.hash === guide.hash) {
      event.preventDefault();
      focusTitle();
    } else window.addEventListener("hashchange", focusTitle, { once: true });
  };
  skinRow.classList.add("skin-settings-row");
  skinRow.append(guide);
  const advancedOpen = foot.querySelector(".settings-advanced")?.open;
  const summary = connectionSummary();
  const language = row("Interface language", languageSwitch);
  const theme = row("Theme", themeSwitch);
  const advanced = el("details", { class: "settings-advanced", open: advancedOpen }, [
    el("summary", { text: t("Advanced") }), skinRow, row("Reduce motion", motion),
    // replaceChildren writes a null as the word "null": the rows only the live page has are left out instead.
    notebookLanguages(), ...[translating && row("Translate pages", translating), ignoredSendersList()].filter(Boolean),
    ...[modelsSection()].filter(Boolean),
    keysLink(),
    el("div", { class: "set-rem" }, [icon("moon"), el("span", { class: "set-state", text: words })]),
    el("div", { class: "memory-legend" }, [el("span", { class: "memory-legend-dot", "aria-hidden": "true", text: "●" }), " " + t("updated last night") + "  ",
      el("span", { class: "uncertain-marker", "aria-hidden": "true", text: "◌" }), t("not confirmed by sources")]),
    el("div", { class: "foot-line" }, [el("span", { class: "foot-facts" }, [REM.version ? el("span", { class: "version", text: "co " + REM.version }) : null,
      el("span", { class: "as-of", id: "rendered-at", text: t("Updated") + " " + asOf })]), shortcutsLink()])]);
  advanced.ontoggle = () => {
    if (advanced.open && !advancedOpen && !MODELS_BUSY) askModels();
  };
  const botPrefs = liveHere() && inCategory("bots").length && el("details", {class: "bot-panel"}, [
    el("summary", {text: t("Bots")}), ...inCategory("bots").map(bot => {
      const editor = botSettings(bot);
      editor.querySelector("summary").textContent = botTitle(bot);
      return editor;
    })]);
  foot.replaceChildren(...[summary, botPrefs, language, el("div", { id: "settings-lang-progress" }, langParts().parts), theme, advanced].filter(Boolean));
  const state = document.getElementById("rem-state");
  state.replaceChildren(icon("moon"));
  state.setAttribute("aria-label", t("REM status") + " · " + words);
  state.classList.toggle("off", nightlyUpdatesOff());
  state.onclick = openSettings;
  if (guideWasFocused) guide.focus({ preventScroll: true });
}
// Where an ignored sender is let back in: a quiet list, each with a worded button. Only the live page has one.
function ignoredSendersList() {
  const found = Object.entries(REM.ignored_senders || {});
  if (!found.length || !liveHere()) return null;
  return el("div", { class: "set-ignored" }, [el("div", { class: "set-k", text: t("Ignored senders") }),
    el("div", { class: "set-note", text: t("Their mail stays out of Today and gets no draft.") }),
    el("ul", {}, found.map(([address, day]) => {
      const back = el("button", { type: "button", class: "btn-quiet", "data-action": "", text: t("Show again") });
      back.onclick = async () => {
        back.disabled = true;
        if (await saveIgnoredSender(address, false)) return;
        back.disabled = false;
        back.textContent = t("Not saved") + " · " + t("Try again");
      };
      return el("li", {}, [el("span", { text: shownAddress(address) }), el("span", { class: "set-note", text: t("Ignored {date}", { date: threadDate(day) }) }), back]);
    }))]);
}
// REM's state in words, never a command (D-60): off, needs attention, or when the next pass runs.
function remStateWords(s) {
  if (nightlyUpdatesOff()) return t("Nightly updates are off.");
  return /^Background needs attention/.test(s.state || "") ? t(scheduleState(s)).replace(/`/g, "")
    : s.next_run ? t("Next pass") + " " + fmtTime(s.next_run) : t(scheduleState(s) || "No pass scheduled").replace(/`/g, "");
}
function shortcutsLink() {
  const button = el("button", { type: "button", class: "btn-quiet shortcuts-open", "data-action": "", text: t("Keyboard shortcuts") });
  button.onclick = () => { document.getElementById("settings").close(); openShortcuts(); };
  return button;
}
function toggleCalm() {
  const calm = document.documentElement.classList.toggle("calm");
  readerStorage("co-rem-calm", calm ? "calm" : "");
  renderSettings();
}

// One page as one row: its name, what it is to you, what is open, when.
function row(r, opts) {
  const k = known(r), sshSource = r.category === "devices" && sshDeviceSource(r);
  // A principle's row says what it rests on and when that was last seen, not the night its file was written (#3588).
  const standing = r.category === "principles" && r.written && !(opts && opts.kind) ? principleFacts(r) : null;
  const policyMeta = ["agents", "devices"].includes(r.category) && typeof policyRowWords === "function" ? policyRowWords(r) : "";
  const meta = sshSource ? [t(sshSource), policyMeta].filter(Boolean).join(" · ")
    : standing ? principleStanding(r).split(" · ")[0] : opts?.kind ? singular(r.category)
    : r.category === "people" ? company(r) : policyMeta;
  const li = el("li", { class: "reader-row" }, [
    el("div", { class: "t" }, [
      el("span", {}, [el("a", { href: href(r), text: pageName(r) }), updatedMarker(r), meta ? el("span", { class: "meta", text: meta }) : null,
        r.category === "people" && restingFriends().has(r.path) ? el("span", { class: "meta", text: t("No chats yet") }) : null, statusPill(r)]),
      sshSource && !k.last ? null : el("span", { class: "when", text: shortDate(standing ? standing.last : k.last) })])]);
  // A page's Tags line is shown by its tag row, never as its summary (#3140: tag-page members read "Tags: pilot").
  const rawBase = /^\s*(?:\*\*)?(?:Tags|标签)(?:\*\*)?\s*[:：]/i.test(k.summary || "") ? "" : k.summary;
  const raw = r.category === "orgs" && typeof stripStaleOrgPeopleCount === "function" ? stripStaleOrgPeopleCount(rawBase) : rawBase;
  const summary = STATEMENT_CATEGORIES.includes(r.category) ? statementLead(summaryLine(r.category === "principles" ? principleLead(raw) : raw)) : summaryLine(raw);
  const lead = summary.length > 220 ? summary.slice(0, 217) + "…" : summary;
  if (lead && !sshSource) li.appendChild(rowLine("hit", raw, lead, r.path));
  const open = threads(r).items[0];
  if (open) li.appendChild(el("div", { class: "hit open" }, [el("span", { class: "k", text: t(DIRECTION_LABEL[open.dir]) }), rowLine("", open.text, displayLine(open.text), r.path, "span")]));
  const u = r.category === "skills" ? skillUsage(r) : null;
  if (u && (u.count || !opts?.hideZeroUsage)) li.appendChild(el("div", { class: "meta usage" }, [t("{n} uses", { n: u.count }) + (u.last ? t(" · last {last}", { last: shortDate(u.last) }) : "")]));
  if (r.installations && r.installations.length > 1) li.appendChild(el("div", { class: "hit ui", text: t("{n} installed copies — open to compare sources", { n: r.installations.length }) }));
  return li;
}
// A list row's line: plain words, unless the line carries a privacy label. Then it goes through inline(), as on the
// page, so the level covers or removes its passage (#2840: no sensitive fact legible at the default, in any list).
function rowLine(cls, raw, plain, from, tag = "div") {
  const attrs = cls ? { class: cls } : {};
  return /[\[［]#?(?:personal|sensitive|private)[\]］]/i.test(raw || "") ? el(tag, { ...attrs, html: inline(raw, from) }) : el(tag, { ...attrs, text: plain });
}
// A decision's lead is what was decided (#3159): not "这项选择作于 2026-11-08 的 10:20，所在会话开始于…", and a date reads once,
// in the reader's words, never as an ISO timestamp.
function statementLead(text) {
  const when = /(?:^|[，,。.;；]\s*)(?:这项(?:选择|决定)(?:作于|做于|是在|发生在)|所在会话开始于|This (?:choice|decision) was (?:made|taken)|The session (?:began|started))[^，,。.;；]*[，,。.;；]?/gi;
  const raw = String(text || "").replace(when, " ");
  const locale = /\p{Script=Han}/u.test(raw) ? "zh-CN" : "en-US";
  const iso = /\b(\d{4}-\d{2}-\d{2})(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?(?:\s*的\s*\d{1,2}:\d{2})?/g;
  return raw.replace(iso, (_, day) => calendarDate(day, locale)).replace(/^[\s，,。.;；]+/, "").replace(/\s*[:：]\s*$/, "").replace(/\s{2,}/g, " ").trim();
}
function alsoOn(records = []) {
  if (!records.length) return null;
  return el("div", { class: "also-on" }, [t("Also on "), ...records.flatMap((r, i) =>
    [i ? ", " : "", el("a", { href: href(r), text: pageName(r) })])]);
}
function threadWho(r) {
  return r.path === REM.owner ? t("Your page") : r.title;
}
// #3158: a row is one line to read at a glance: dates in the reader's words, a long quote one level down (原话,
// one click), the sources on hover. The quote is kept, never cut.
function rowWords(text) {
  const quote = /\s*[:：—–-]?\s*[“"]([^”"]{24,})[”"](\.?)/.exec(text);
  const after = quote ? text.slice(quote.index + quote[0].length) : "";
  const joiner = quote && /^\s+[A-Z\p{Script=Han}]/u.test(after) ? "." : "";
  const rawLead = quote ? text.slice(0, quote.index) + joiner + after : text;
  const locale = /\p{Script=Han}/u.test(rawLead) ? "zh-CN" : uiLocale();
  const lead = rawLead
    .replace(/\b(\d{4}-\d{2}-\d{2})\b/g, day => calendarDate(day, locale))
    .replace(/\s*[,，]?\s*[:：—–-]+\s*\./g, ".")
    .replace(/,\./g, ".")
    .replace(/\s*[,，:：—–-]\s*$/, "")
    .replace(/\s{2,}/g, " ")
    .trim();
  const q = quote ? quote[1].trim() : "";
  return { lead: lead || q, quote: lead ? q : "" };
}
function threadRow(r, thread, withPage, also = [], grouped = false, strip = false) {
  const cites = (thread.text.match(/\[W?\d{1,3}\]/g) || []).join(" ");
  const { lead, quote } = rowWords(withoutDateClutter(thread.text, thread));
  const text = lead + " " + cites;
  return el("li", { class: "thread " + thread.dir + (grouped ? " grouped" : "") }, [
    grouped ? null : el("span", { class: "dir", text: t(DIRECTION_LABEL[thread.dir]) }),
    el("div", {}, [el("div", { class: "what", html: inline(text, r.path) }),
      withPage ? el("div", { class: "who" }, [el("a", { href: href(r), text: threadWho(r) }), r.path === REM.owner ? "" : " · " + singular(r.category)]) : null,
      quote ? el("details", { class: "row-quote" }, [el("summary", { text: t("Their words") }), el("q", { text: quote })]) : null,
      withPage ? alsoOn(also) : null, threadActions({ r, t: thread, also }, !withPage, strip), draftNote(threadDraft({ r, t: thread, also }))]),
    // A stale promise keeps its date but not the red (staleEntry): it is asked about, not burning.
    el("span", { class: "when" + (thread.due && thread.due < calendarDay(REM.as_of) && !staleEntry({ r, t: thread }) ? " overdue" : (!thread.due && daysSince(thread.since) === 0) ? " today" : ""), title: (thread.since ? t("since ") + threadDate(thread.since) : "") + (thread.due ? t(" · due ") + threadDate(thread.due) : "") }, [threadAge(thread), blockerTag(thread)])]);
}

function emptyLine(thread) {
  const calm = thread.calm ? withoutDateClutter(thread.calm) : "";
  return el("p", { class: "empty-line", text: !calm || /^Nothing\.?$/i.test(calm) ? t("Nothing open.") : calm });
}
function emptyState(lead, action = "Explore memory →", href = "#view=graph", clear = null) {
  const link = el("a", { href, text: t(action) });
  if (clear) link.onclick = event => { event.preventDefault(); clear(link); };
  return el("div", { class: "empty reader-empty" }, [el("span", { class: "lead", text: t(lead) }), link]);
}
function sectionHead(title, note) {
  title = t(title);
  return el("h2", { class: "section" }, [el("span", { text: title }), note ? el("span", { class: "n" }, [t(note)]) : null]);
}
function capFirst(text) {
  const word = text.match(/^\p{L}+(?=\s|$)/u)?.[0];
  return word && word === word.toLowerCase() ? text.charAt(0).toUpperCase() + text.slice(1) : text;
}
function newestStanding(r) {
  if (r.category !== "projects" || r.path === REM.owner) return "";
  const lines = (section(r, "where it stands")?.text || "").split("\n")
    .map(line => /^\s*-\s+(\d{4}-\d{2}-\d{2})\s*[:：—–-]\s*(.+)/.exec(line))
    .filter(line => line && !/^Unknown\b/i.test(line[2].trim()));
  lines.sort((a, b) => b[1].localeCompare(a[1]));
  return lines[0]?.[2] || "";
}
function memoryStatement(r) {
  const insight = section(r, "insight");
  const lines = insight ? listItems(insight.text) : [];
  // Lead project pages with the current finding; the full note preserves patterns.
  const preferred = r.path === REM.owner ? ["Changed", "Now"]
    : r.category === "projects" ? ["Now", "At stake", "Changed", "Pattern"] : ["Now", "Changed"];
  const line = preferred.map(kind => lines.find(item => new RegExp("^" + kind + "[:：]", "i").test(item))).find(Boolean)
    || lines.find(item => /^At stake[:：]/i.test(item)) || lines[0];
  const current = section(r, "where it stands");
  const statement = newestStanding(r) || (line ? line.replace(/^(?:Changed|Now|At stake|Pattern|现在|变化|利害|模式)[:：]\s*/i, "") : current?.text || known(r).summary);
  const first = statement.split("\n").find(line => plainLine(line, true)) || "";
  return plainLine(capFirst(listItems(first)[0] || ""), true);
}
function memoryConnection(records) {
  const visible = new Set(listedRecords().map(r => r.path));
  for (const r of records) {
    for (const match of r.text.matchAll(/\[[^\]]+\]\(([^)]+\.md)\)/g)) {
      const other = byPath(resolve(r.path, match[1]));
      if (!other || other.path === r.path || !visible.has(other.path)) continue;
      return el("div", { class: "memory-connection" }, [
        el("span", { class: "label", text: t("Related pages") }),
        el("a", { href: href(r), text: r.title }),
        el("span", { class: "relation", "aria-hidden": "true", text: "↔" }),
        el("a", { href: href(other), text: other.title }),
        el("span", { class: "basis", text: t("Linked in {name}'s page", { name: r.title }) })]);
    }
  }
  return null;
}
// A record page not yet in the reader's language shows its original quietly (D-103). The owner read the old
// 原文 chip above every name as jargon (sprint 15): a page simply in English with no translation on its way says
// nothing, and one on its way says so in words, one meta-size line under the header, by the body it describes.
// Opening the page only moves it up the nightly queue (translate.request); nothing translates it while it is
// open, so the line never says "translating". The title says what happens next.
function translationLine(r) {
  if (uiLanguage === "en" || (uiLanguage === "zh" ? hasChinese(r) : r.translations?.[uiLanguage]) || r.written_in?.toLowerCase().split("-")[0] === uiLanguage) return null;
  // Only when one can arrive: queued from this live page, or a nightly target with background updates on.
  const queued = translationQueued(r), nightly = REM.status?.worker?.enabled && REM.status?.translation_coverage?.[uiLanguage]?.requested;
  if (!queued && !nightly) return null;
  const go = translateAll();
  return el("p", { class: "translation-line", text: t("Not translated yet — showing the original"),
    title: t(REM.status?.worker?.enabled ? "Queued for the next translation pass" : "Translation pending — background updates off") }, go ? [go] : undefined);
}
// A current Chinese version of the page in any region: a zh-TW or zh-CN cache is read as 中文 too.
function hasChinese(r) {
  return Object.keys(r?.translations || {}).some(tag => /^zh(?:-|$)/i.test(tag));
}
function originalMark(lead = false) {
  return el("span", { class: "lang-status" + (lead ? " lead" : ""), text: t("Original"), title: t("No Chinese translation yet; showing original") });
}
// Today's and Maybe over's rows carry the page header's 原文 when their page has no current Chinese version
// (what translationLine reads), first, so a closed row's ellipsis never cuts it off. A row of Chinese words
// keeps no mark even then: names, codes and English terms inside it ("跟进 Jordan Lee 的 Q3 pricing proposal")
// would outvote the Han characters in a script count, and the row is already in the reader's language.
function rowMark(words, r) {
  if (uiLanguage !== "zh" || hasChinese(r) || /[\u4e00-\u9fff]{2}/.test(words)) return null;
  return originalMark(true);
}
function wordsLine(name, words, r, after, attrs = {}) {
  const mark = rowMark(words, r);
  return mark ? el("p", { class: name, ...attrs }, [mark, words, ...after]) : el("p", { class: name, text: words, ...attrs }, after);
}
// The language a text is written in, by script, as languages.language_of decides it: Han counts per
// character, other scripts per word, kana outrank shared Han, and under three it is too short to say.
function textLanguage(text) {
  const SCRIPT_WORDS = { ja: /[\u3040-\u30ff]/g, ko: /[\uac00-\ud7af]/g, zh: /[\u4e00-\u9fff]/g, ru: /[\u0400-\u04ff]+/g, ar: /[\u0600-\u06ff]+/g, en: /[A-Za-z]+/g };
  const words = Object.fromEntries(Object.entries(SCRIPT_WORDS).map(([tag, pattern]) => [tag, (String(text || "").match(pattern) || []).length]));
  if (Object.values(words).reduce((sum, n) => sum + n, 0) < 3) return null;
  if (words.ja) { words.ja += words.zh; delete words.zh; }
  return Object.entries(words).reduce((best, entry) => entry[1] > best[1] ? entry : best)[0];
}
// The draft's gist is a summary, not a translation, and the writer may miss the owner's language:
// the title names its language whenever that is not the reader's, so a Chinese-side label never sits over English.
function gistTitle(gist) {
  // A run of Han is Chinese however many English names sit in it (rowMark says why).
  const language = /[\u4e00-\u9fff]{2}/.test(gist) ? "zh" : textLanguage(gist);
  return t("Gist") + (language && language !== uiLanguage ? " · " + nativeName(language) : "");
}
function claimValue(claim, r, after, compact = false) {
  let value = after ? claim.after : claim.before, original = uiLanguage !== "en";
  if (after && original && r.translations?.[uiLanguage]
      && plainLine(factText({ ...r, readLanguage: "" }, claim.field)) === plainLine(claim.after)) {
    const translated = factText({ ...r, readLanguage: uiLanguage }, claim.field);
    if (translated) { value = translated; original = false; }
  }
  // The 原文 mark stays outside the strike-through: it labels the language, not the old value.
  value = localDates(compact ? plainLine(value) : value);  // the reader's dates, never 2026-11-18T14:00:00Z
  return el("span", {}, [el(after ? "span" : "del", { text: value }), original ? originalMark() : null]);
}
function changeCard(claim) {
  const r = byPath(claim.record);
  if (!r) return null;
  const card = el("article", { class: "claim-card reader-sheet" }, [
    el("span", { class: "claim-kind", text: claim.kind === "newly recorded" ? t("Newly recorded · supported") : t("Revised in memory · supported") }),
    el("h3", {}, [el("a", { href: href(r), text: r.title }), " / " + t(claim.field)]),
    claim.before ? el("p", { class: "before" }, [t("Before: "), claimValue(claim, r, false)]) : null,
    el("p", { class: "after" }, [t("Now: "), claimValue(claim, r, true)]),
    el("a", { href: href(r) + "&h=src-" + (claim.sources || [""])[0].toLowerCase(),
      text: t("Open the page and source →") })]);
  return card;
}
function firstMapBrief() {
  const counts = Object.values(REM.counts || {});
  const mapped = counts.reduce((n, row) => n + (row.mapped || 0), 0);
  const written = counts.reduce((n, row) => n + (row.written || 0), 0);
  if (lastPass() || !mapped || written) return null;
  const people = notebookTotal("people");
  const { held, service } = peopleExclusions();
  const preview = el("span", { text: t(REM.status?.worker?.enabled ? "Unwritten pages queued for tonight" : "Unwritten pages pending — background updates off") });
  const brief = el("section", { class: "morning first-map", "aria-label": t("Source map and next step") }, [
    el("div", { class: "morning-top" }, [el("div", {}, [
      el("span", { class: "morning-kicker", text: t("Source map") }),
      el("h2", { text: t("{n} records mapped", { n: mapped }) })]),
      el("span", { class: "morning-time", text: t("0 memories written") })]),
    el("p", { class: "memory-empty", text: t("People, projects, organisations and skills are ready to explore. These are metadata starting points, not investigated findings.") }),
    el("div", { class: "first-map-actions" }, [el("a", { href: "#c=people", text: t("Browse {n} people →", { n: people }) }), preview])]);
  if (held || service) brief.appendChild(el("p", { class: "first-map-held", text:
    (held ? t("{n} possible contacts are held for review and excluded from the People count.", { n: held }) : "") +
    (service ? (held ? " " : "") + t("{n} service or institutional senders are excluded from People.", { n: service }) : "") }));
  return brief;
}
function overnightChange(claim) {
  const r = byPath(claim.record);
  if (!r) return null;
  return el("li", { class: "overnight-change" }, [el("a", { href: href(r), text: r.title }),
    el("span", { class: "meta", text: " · " + t(claim.field) }),
    el("span", { class: "claim-values" }, [claim.before ? claimValue(claim, r, false, true) : null,
      claim.before ? " → " : "", claimValue(claim, r, true, true)]),
    el("a", { href: href(r) + "&h=src-" + (claim.sources || [""])[0].toLowerCase(), text: t("source"), title: t("Supported by the cited source") })]);
}
// What REM handled, one line per kind of work, each naming whom it was for.
const NIGHT_DONE = [["prepared", "1 thing has a reply drafted", "{n} things have a reply drafted"],
  ["task", "Prepared 1 task", "Prepared {n} tasks"], ["no_reply", "1 thing needs no reply", "{n} things need no reply"],
  ["already_handled", "1 thing was already handled", "{n} things were already handled"],
  ["could_not_prepare", "Could not draft for 1 person", "Could not draft for {n} people"]];
// One tally of what REM did with the open items it went through. The side line's number, the sheet's lines
// and the Overnight section's sentence all read it, so they cannot disagree: on real data the line gave a count
// while the section below spoke only of reworded pages. Every kind counts items, so the lines add up to the
// number; the people are named beside them. What REM could not draft is listed but is not "handled".
function nightTally() {
  const outcomes = [...new Map((REM.night_outcomes || []).map(o => [o.key, o])).values()];
  const kinds = NIGHT_DONE.map(([kind, one, many]) => {
    const items = outcomes.filter(o => o.kind === kind), records = [...new Set(items.map(o => o.record))].filter(path => path !== REM.owner).map(byPath).filter(r => r && !r.private);
    return { kind, records, text: n => t(n === 1 ? one : many, { n }), n: REM.night_counts ? (REM.night_counts[kind] || 0) : items.length };
  });
  // Replies REM sent itself after the 10-minute hold (direct send).
  const sent = [...new Set((REM.sent_by_rem || []).map(row => row.title).filter(Boolean))];
  const n = kinds.filter(kind => kind.kind !== "could_not_prepare").reduce((sum, kind) => sum + kind.n, 0) + sent.length;
  return { kinds, sent, n };
}
function nightDone(tally = nightTally()) {
  const rows = tally.kinds.map(({ kind, records, text, n }) => n ? el("li", { "data-kind": kind }, [el("b", { text: text(n) }), nightNames(records)]) : null).filter(Boolean);
  const sent = tally.sent;
  if (sent.length) rows.unshift(el("li", { "data-kind": "sent" }, [el("b", { text: t(sent.length === 1 ? "Replied to 1 person for you" : "Replied to {n} people for you", { n: sent.length }) }),
    el("span", { class: "who", text: sent.join(uiLanguage === "zh" ? "、" : ", ") })]));
  if (!rows.length) return null;
  return el("section", { class: "night-done", "aria-label": t("What REM handled") }, [el("h2", { text: t("What REM handled") }), el("ul", {}, rows)]);
}
// The same tally as one sentence: "REM handled 6 things overnight: 3 things have a reply drafted; …".
function nightTallyLine(tally = nightTally()) {
  if (!tally.n) return null;
  const lower = text => uiLanguage === "zh" ? text : text[0].toLocaleLowerCase() + text.slice(1);
  const parts = [...(tally.sent.length ? [t(tally.sent.length === 1 ? "Replied to 1 person for you" : "Replied to {n} people for you", { n: tally.sent.length })] : []),
    ...tally.kinds.filter(kind => kind.kind !== "could_not_prepare" && kind.n).map(kind => kind.text(kind.n))].map(lower);
  const zh = uiLanguage === "zh";
  return el("p", { class: "night-tally" }, [t(tally.n === 1 ? "REM handled 1 thing" : "REM handled {n} things", { n: tally.n })
    + (zh ? "：" : ": ") + parts.join(zh ? "，" : "; ") + (zh ? "。" : ".")]);
}
function nightNames(records) {
  const shown = records.slice(0, 3);
  return el("span", { class: "who" }, [...shown.flatMap((r, i) => [i ? (uiLanguage === "zh" ? "、" : ", ") : "", el("a", { href: href(r), text: threadWho(r) })]),
    records.length > 3 ? " " + t("+{n} more", { n: records.length - 3 }) : ""]);
}
function morningBrief() {
  const pass = lastPass(), claims = pass?.claims || [];
  const first = firstBuild(), title = first ? "First build" : "Overnight";
  const brief = el("section", { class: "overnight", "aria-label": t(title) }, [sectionHead(title), nightTallyLine()].filter(Boolean));
  if (first) {
    if (pass.changed.length) brief.appendChild(el("p", { class: "quiet-line", text: t("Your notebook was just built. Overnight changes appear here after the next update.") }));
    if (!pass.failed.length && nightlyUpdatesOff()) brief.appendChild(el("div", { class: "translation-note" }, [
      el("p", { text: t("Nightly updates are off.") })]));
  } else if (claims.length) {
    brief.appendChild(el("ul", { class: "overnight-changes" }, claims.slice(0, 3).map(overnightChange).filter(Boolean)));
    if (claims.length > 3) brief.appendChild(el("a", { class: "brief-more", href: "#view=changes", text: t("All {n} changes →", { n: claims.length }) }));
  } else {
    brief.appendChild(el("p", { class: "quiet-line pages-line", text: pagesLine(pass) }));
  }
  if (pass?.failed?.length) brief.append(failureSummary(pass), el("a", { class: "brief-more", href: "#view=activity", text: t("Review failed runs →") }));
  return brief;
}
// The pages' half of the night, said as pages, so it never reads as "nothing happened" under the tally of
// what REM handled; a pass older than a day and a half names its date instead of calling itself last night.
function pagesLine(pass) {
  const runN = pass?.runChanged ? pass.runChanged.length : (pass?.changed?.length || 0);
  const stampN = pass?.stampChanged?.length || 0;
  const localPassDay = pass?.localDate || (pass ? (typeof localDay === "function" ? localDay(pass.latest) : calendarDay(new Date(pass.latest).toISOString())) : "");
  const values = { n: runN || stampN, date: localPassDay ? (typeof calendarDate === "function" ? calendarDate(localPassDay) : fmtDate(localPassDay)) : "" };
  const dated = pass && (pass.isLastNight === false || (Date.parse(REM.as_of) - pass.latest > 36 * HOUR));
  if (dated) {
    if (!runN && stampN) return t(stampN === 1 ? "Pages were last updated {date}: no content diffs; 1 page had a metadata update."
      : "Pages were last updated {date}: no content diffs; {n} pages had metadata updates.", values);
    return t(!runN ? "Pages were last updated {date}: nothing new about your people or projects."
      : runN === 1 ? "Pages were last updated {date}: nothing new about your people or projects; 1 page was only reworded."
      : "Pages were last updated {date}: nothing new about your people or projects; {n} pages were only reworded.", values);
  }
  if (!runN && stampN) return t(stampN === 1 ? "No page content changed last night; 1 page had a recent metadata update."
    : "No page content changed last night; {n} pages had recent metadata updates.", values);
  return t(!runN ? "Pages about your people and projects gained nothing new last night."
    : runN === 1 ? "Pages about your people and projects gained nothing new last night; 1 page was only reworded."
    : "Pages about your people and projects gained nothing new last night; {n} pages were only reworded.", values);
}
function failureSummary(pass) {
  // Name the recovery step without exposing private runner output.
  const errors = pass.failed.map(run => String(run.error || "")).join("\n"), reasons = [...new Set(pass.failed.flatMap(run => run.failure_reasons || []))];
  if (/authenticate|authentication|\b40[13]\b|request not allowed/i.test(errors)) reasons.push("Model access was refused. Restore access before retrying.");
  if (/timeout|timed out/i.test(errors)) reasons.push("A request timed out.");
  if (/quota|usage limit|rate limit|\b429\b/i.test(errors)) reasons.push("A model usage limit was reached.");
  if (!pass.changed.some(r => r.path !== REM.owner && known(r).status !== "Mapped")) reasons.push("No memory pages were written in the last pass.");
  return el("p", { class: "quiet-line", text: t(pass.failed.length === 1 ? "{n} investigation failed. " : "{n} investigations failed. ", { n: pass.failed.length }) + [...new Set(reasons)].map(reason => t(reason)).join(" ") });
}
// Remove presentation metadata only; commitments and quoted evidence keep their dates.
function withoutDateClutter(text, { since = "", due = "" } = {}) {
  const quotes = [];
  text = text.replace(/"(?:[^"\\]|\\.)*"|“[^”]*”|‘.*?’(?!\p{L})|「[^」]*」|『[^』]*』|(?<!\p{L})'.*?'(?!\p{L})/gu,
    quote => { quotes.push(quote); return "\u0005" + (quotes.length - 1) + "\u0005"; });
  let words = text.replace(/^\s*(\d{4}-\d{2}-\d{2})\s*[:：]\s*/, (clause, day) => since === day ? "" : clause)
    .replace(/(?:最近联系|Last contact)[:：]\s*\d{4}-\d{2}-\d{2}(?:[,，]\s*(?:邮件|mail|email))?\s*(?:[\[［]W?\d{1,3}[\]］]\s*)*(?:[.!?。！？]|$)/gi, "")
    .replace(/[;；]?\s*open as of\s*[:：]?\s*\d{4}-\d{2}-\d{2}/gi, "")
    .replace(/\s*(?:since\s*[:：]?\s*|(?:从|自)\s*)(\d{4}-\d{2}-\d{2})(?:\s*(?:起|开始))?/gi,
      (clause, day) => since && day === since ? "" : clause)
    .replace(/\s*[—–-]\s*\d+\s+days\b/gi, clause => since ? "" : clause)
    .replace(/\s*[—–-]?\s*[（(]\d{4}-\d{2}-\d{2}[)）]/g, (clause, at, all) =>
      /(?:\b(?:dated|on|by|until|before|after)|日期为|截止于|于)\s*$/i.test(all.slice(0, at)) ? clause : "")
    .replace(/\s*[—–;；,-]\s*due\s*[:：]?\s*(\d{4}-\d{2}-\d{2})(?:,\s*overdue)?/gi, (clause, day) => due === day ? "" : clause)
    .replace(/[,，]?\s*已过\s*\d+\s*天/g, clause => since ? "" : clause);
  const removedDate = words !== text;
  // Mark citation gaps so only punctuation joined by their removal is collapsed.
  words = words.replace(/(?:\s*[\[［]W?\d{1,3}[\]］])+/g, "\u0004")
    .replace(/([,;:—，；：])(?:\s*\u0004\s*[,;:—，；：])+/g, "$1").replace(/\u0004/g, "");
  if (removedDate) words = words.replace(/([,;:—，；：])(?:\s*[,;:—，；：])+/g, "$1").replace(/\s+([,;:，；：])/g, "$1");
  if (words !== text) words = words.replace(/^[\s,;:—，；：]+/, "")
    .replace(/^\p{Ll}/u, letter => letter.toLocaleUpperCase());
  return words
    .replace(/\s*[—–:：;,，；-]+\s*(?=[.!?。！？]|$)/g, "")
    .replace(/[;；]\s*with you(?=[.!?。！？]?$)/gi, "")
    .replace(/[;；]\s*(?=[.!?。！？]?$)/g, "")
    .replace(/,\./g, ".")
    .replace(/\boverdue and;/gi, "overdue;")
    .replace(/\s+([.!?。！？])/g, "$1").trim()
    .replace(/\u0005(\d+)\u0005/g, (_, i) => quotes[i]);
}
// A Today line whose every clause is labelled: at Cover sensitive, taking the passages out left only "— due 9 Dec."
// (rc44 hunt), so the row says what it is instead. At Show all the labels go and every word stays (owner,
// 2026-11-20: "全部显示的时候，应该把这些都显示出来").
function morningWords(text, r, thread = {}) {
  const labelled = hasPrivacy(text);
  text = privacyLevel === "all" ? String(text).replace(/\s*[\[［]#?(?:personal|sensitive|private)[\]］]/gi, "") : unlabelled(text);
  const left = text.replace(/\[W?\d{1,3}\]|[\[［]#?(?:personal|sensitive|private)[\]］]/gi, "").replace(/[—–-]?\s*due\s+\d{4}-\d{2}-\d{2}/gi, "").replace(/[\s—–\-.,;:。，；：]+/g, "");
  if (labelled && !/[\p{L}\p{N}]/u.test(left)) return { words: t("A sensitive item (covered)"), context: "", covered: true };
  const cites = [...new Set(text.match(/\[W?\d{1,3}\]/g) || [])].join(" ");
  const words = withoutDateClutter(plainLine(capFirst(threadWords(text, r))), thread);
  return { words, context: cites };
}
// A copied obligation belongs on its named counterpart's page, once per morning.
function morningEntries(entries) {
  return todayEntries(entries, "morning");
}

function threadDate(day) {
  return fmtDate(day);
}
function dueLabel(thread) {
  return t(thread.due < calendarDay(REM.as_of) ? "overdue · " : "due ") + threadDate(thread.due);
}

function taskResult(entry) {
  const task = rowTask(entry);
  if (!task || (!task.result && !REM.live)) return null;
  const pLevel = typeof privacyLevel === "string" ? privacyLevel : "all";
  const markRe = /[ \t]*[\[［]#?(?:personal|sensitive|private)[\]］]/gi;
  const rawCtx = [entry?.t?.originalText || entry?.t?.text || "", task?.summary || "", task?.reason || "", task?.reply || "", task?.step?.summary || ""].join(" ");
  const level = /[\[［]#?sensitive[\]］]/i.test(rawCtx) ? "sensitive" : (/[\[［]#?(?:personal|private)[\]］]/i.test(rawCtx) || entry?.r?.private ? "personal" : "");
  if (level && pLevel === "public") return null;
  // A run shows on the row itself (handOff): here only a task that waits, and a finished one's reply to send.
  // Live, a finished run's next step is on its row (summary, 用这个回复起草, the report in the side card, #3147). A
  // snapshot (the phone) can neither open that card nor draft, so there a finished run shows its one-line summary,
  // and the reply it wrote, if any, to read and copy. Never a file path or a notice that REM did it.
  const snapshotDone = !liveHere() && task.result === "completed";
  if (handed(task) && !snapshotDone) return null;
  const labels = {ready: "Awaiting approval", waiting: task.wait === "budget" ? "Queued: budget used up" : "Queued: later tonight", completed: "Completed"};
  const cleanReason = task.reason ? String(task.reason).replace(markRe, "").trim() : "";
  const cleanSum = snapshotDone && summaryHere(task.summary) ? String(summaryHere(task.summary)).replace(markRe, "").trim() : "";
  const result = el("section", {class: "task-result" + (level ? " private" : ""), ...(level ? { "data-level": level } : {}), "aria-label": t("Task result")}, [
    el("strong", {role: "status", text: t(labels[task.result || "ready"] || "Task")}),
    cleanReason ? el("p", {text: cleanReason}) : null, cleanSum ? el("p", {text: cleanSum}) : null]);
  if (snapshotDone && task.reply && !(level === "sensitive" && pLevel === "cover")) {
    const replyText = String(task.reply).replace(markRe, "").trim();
    const reply = el("textarea", {readonly: "", "aria-label": t("Prepared reply")});
    reply.value = replyText;
    const copy = el("button", {type: "button", class: "btn-quiet", "data-action": "", text: t("Copy prepared reply")});
    copy.onclick = () => copyToClipboard(replyText);
    result.append(reply, copy);
  }
  return result;
}

// #3364 Part A: One authoritative translation count shared across Today, Knowledge, Keys, People, Topic, Graph & Settings.
const TRANSLATABLE_CATEGORIES = ["people", "orgs", "projects", "decisions", "principles", "knowledge", "skills"];
function listedTranslatablePages() {
  return (REM.records || []).filter(r => r.written && TRANSLATABLE_CATEGORIES.includes(r.category)
    && !r.needs_review && !r.service && !r.catalog_parent);
}
function authoritativeTranslationCounts() {
  const job = typeof translateAllJob !== "undefined" && translateAllJob ? translateAllJob : {};
  const busy = ["starting", "running", "stopping"].includes(job.state);
  if (job.total != null && job.done != null) {
    const total = Math.max(0, Number(job.total) || 0);
    const done = Math.max(0, Math.min(total, Number(job.done) || 0));
    return { total, done, left: Math.max(0, total - done), busy, job, source: "job" };
  }
  const pre = (typeof detailReady === "undefined" || !detailReady) && Number.isFinite(REM.untranslated_count);
  if (pre) {
    const left = Math.max(0, Number(REM.untranslated_count) || 0);
    const total = Number.isFinite(REM.written_count) ? Math.max(left, Number(REM.written_count)) : left;
    return { total, done: Math.max(0, total - left), left, busy, job, source: "snapshot" };
  }
  const pages = listedTranslatablePages();
  const missing = pages.filter(r => !hasChinese(r) && !/^zh(?:-|$)/i.test(r.written_in || ""));
  return { total: pages.length, done: pages.length - missing.length, left: missing.length, busy, job, source: "records" };
}
if (typeof untranslatedPages === "function") {
  untranslatedPages = function() {
    return listedTranslatablePages().filter(r => !hasChinese(r) && !/^zh(?:-|$)/i.test(r.written_in || ""));
  };
}
if (typeof langParts === "function") {
  langParts = function() {
    const { total, done, left, busy, job } = authoritativeTranslationCounts();
    const parts = [];
    if (uiLanguage === "zh" && busy) {
      parts.push(el("span", { text: job.total != null ? t("Chinese {n} / {m}", { n: done, m: total }) : t("Getting the pages ready…") }));
      const stop = el("button", { type: "button", class: "lang-act", text: t("Stop") });
      stop.disabled = job.state === "stopping";
      stop.onclick = () => translateAllSend("stop");
      parts.push(stop);
    } else if (uiLanguage === "zh" && left) {
      const run = (REM.logs || REM.brief_logs || []).find(run => /translat/.test(run.phase || ""));
      const failed = run?.translation_failures ?? (run?.pages || []).filter(page => page.outcome === "failed").length;
      if (failed) parts.push(el("span", { class: "lang-failed", text: t(failed === 1 ? "{n} page could not be translated." : "{n} pages could not be translated.", { n: failed }) }));
      parts.push(el("span", { text: t("{n} pages not in Chinese yet", { n: left }), title: t("Chinese {n} / {m}", { n: total - left, m: total }) }));
      if (liveHere()) {
        const go = el("button", { type: "button", class: "lang-act", text: t("Translate") });
        go.onclick = () => translateAllSend("start");
        parts.push(go);
      } else parts.push(el("span", { class: "lang-when", text: t("tonight") }));
    }
    return { parts, busy, left, job };
  };
}
// #3438: Consistent local-time night window & clean separation of run rewrites vs metadata/date stamp updates.
function localNightDay(ms) {
  if (typeof localDay === "function") return localDay(ms);
  const d = new Date(ms);
  const pad = n => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
if (typeof lastPass === "function") {
  lastPass = function() {
    const logs = passRuns().filter(run => !isNaN(runTime(run)));
    if (!logs.length) return null;
    const asOf = Date.parse(REM.as_of || "") || (typeof clockNow === "function" ? clockNow() : Date.now());
    const latest = Math.max(...logs.map(runTime));
    const windowStart = latest - 18 * HOUR;
    const isLastNight = (asOf - latest) <= 36 * HOUR;
    const runs = logs.filter(run => runTime(run) >= windowStart);
    const runChangedSet = new Set();
    for (const run of runs) for (const path of run.changed || []) if (byPath(path) && path !== "skills/catalog/index.md") runChangedSet.add(path);
    const startDay = localNightDay(windowStart), endDay = localNightDay(latest);
    const stampChangedSet = new Set();
    for (const r of listedRecords()) {
      if (runChangedSet.has(r.path)) continue;
      const m = /\b(?:investigated|updated)\s+(\d{4}-\d{2}-\d{2})/.exec((STAMP.exec(r.text) || [""])[0]);
      if (m && m[1] >= startDay && m[1] <= endDay) stampChangedSet.add(r.path);
    }
    const runChanged = [...runChangedSet].map(byPath).sort(byActivity);
    const stampChanged = [...stampChangedSet].map(byPath).sort(byActivity);
    const changed = [...new Set([...runChangedSet, ...stampChangedSet])].map(byPath).sort(byActivity);
    const sources = [...new Set(runs.flatMap(run => Array.isArray(run.sources) ? run.sources.map(sourceName) : []).filter(Boolean))];
    const failed = runs.filter(run => FAILED.test(String(run.outcome || "")) && !/translat/.test(run.phase || ""));
    const items = runs.reduce((n, run) => n + (Number(run.items) || 0), 0);
    const claims = runs.flatMap(run => Array.isArray(run.claim_changes) ? run.claim_changes : [])
      .filter(claim => byPath(claim.record) && (claim.sources || []).length && !sameClaim(claim.before || "", claim.after || ""));
    return { latest, windowStart, isLastNight, localDate: endDay, runs, changed, runChanged, stampChanged, sources, failed, items, claims };
  };
}
if (typeof updatedMarker === "function") {
  updatedMarker = function(r, withLabel = false) {
    if (firstBuild(memoryPass) || !memoryPass || memoryPass.isLastNight === false) return null;
    const pool = memoryPass.runChanged || memoryPass.changed || [];
    if (!pool.some(page => page.path === r.path)) return null;
    if (!withLabel) return el("span", { class: "fresh-label", text: t("last night"), title: t("Updated in last night's pass") });
    const dot = el("span", { class: "fresh-dot", role: "img", text: "●", title: t("updated last night"), "aria-label": t("updated last night") });
    return el("span", { class: "updated-label" }, [dot, t("updated last night")]);
  };
}


// Models (#3496 PR 2): the runner and the five levels in the one place a model can be changed, because a
// model REM cannot run is a failure at 01:00, not here. The rows come from REM.models, the page's own saved
// mapping, so drawing them never waits on a provider; the provider list arrives with GET /rem/models the
// first time the sheet opens. Every change is one POST — set_config(check=True) behind it — and the Host
// keeps the previous files byte for byte, so Undo puts back the exact mapping rather than a re-written one.
let MODELS = null;          // the Host's {mapping, providers} once asked; null until then
let MODELS_ERROR = "", MODELS_BUSY = false;

function modelsLive() {
  return liveHere() && !!REM.models;
}
// A model that names its provider can only run on ConnectOnion's own loop (co_ai/harness.py).
function modelIsLocal(model) {
  return /^(?:ollama|co|groq|openrouter|grok|mistral)\//.test(model || "");
}
// The config key of a level row: "level 1" is models.level1, and investigation is models.investigate.
function modelKey(row) {
  return row.level === "investigate" ? "investigate" : row.level.replace("level ", "level");
}
function modelWords(row) {
  return t("{run} at {effort}", { run: row.run_on, effort: t(row.effort) });
}

// The provider list is asked for once per sheet, and only in the live reader: a saved copy has no Host.
async function askModels(again) {
  if (!modelsLive() || (MODELS && !again)) return;
  MODELS_BUSY = true; renderSettings();
  const reply = await fetch("/rem/models").then(response => response.json().then(body => ({ ...body, ok: response.ok })), () => ({ ok: false }));
  MODELS_BUSY = false;
  if (reply.ok) {
    // The Host, not the page build, holds the one Undo: a page built before the change must not say
    // "nothing to put back" while the Host still can (the build runs in another process).
    MODELS = reply; MODELS_ERROR = "";
    REM.models.can_undo = !!reply.can_undo;
  } else if (reply.error) MODELS_ERROR = reply.error;
  renderSettings();
}

// One change, one reply: the saved mapping, or the server's refusal in its own words (it says what to run).
async function saveModels(body) {
  MODELS_BUSY = true; MODELS_ERROR = ""; renderSettings();
  const reply = await hostPost("/rem/models", body);
  MODELS_BUSY = false;
  if (!reply.ok) {
    MODELS_ERROR = reply.error || t("Not saved") + " · " + t("Try again");
    renderSettings();
    return;
  }
  REM.models = reply.mapping;
  MODELS = { ...(MODELS || {}), ...reply.mapping };
  renderSettings();
}

function modelsSection() {
  const saved = REM.models;
  if (!saved || !saved.levels) return null;
  const live = modelsLive();
  // Its own section after Appearance, headed the same way (#3496): Settings keeps main's layout.
  const box = el("section", { class: "set-models settings-models", "aria-labelledby": "models-title" }, [
    el("h3", { id: "models-title", text: t("Models") }),
    el("div", { class: "set-note", text: t("Which model runs each level. Choosing a local model (ollama/…) also switches the runner to ConnectOnion, because that is the loop that can run it.") }),
    modelsRunnerRow(saved, live)]);
  if (live) box.appendChild(modelsSwitchRow(saved));
  for (const row of saved.levels) box.appendChild(modelsLevelRow(saved, row, live));
  if (live && MODELS?.providers) box.appendChild(modelsProviders(MODELS.providers));
  if (live && !MODELS) box.appendChild(el("div", { class: "set-note", text: MODELS_BUSY
    ? t("Reading the providers…") : t("The provider list could not be read; the saved mapping is above.") }));
  if (MODELS_ERROR) box.appendChild(el("div", { class: "set-model-error", role: "status", text: MODELS_ERROR }));
  if (live && saved.can_undo) box.appendChild(modelsUndoRow());
  if (!live) box.appendChild(el("div", { class: "set-note", text: t("A saved copy shows what REM runs on. Change it in the app.") }));
  return box;
}

const MODEL_RUNNER_NAMES = { codex: "Codex", "claude-code": "Claude Code", coai: "ConnectOnion" };
// What each runner can and cannot run, in one line: the two bring their own catalogue, so no local model.
function modelRunnerWords(runner) {
  return runner === "coai" ? t("Runs the models listed here, local ones included.")
    : t("Runs its own model catalogue; a local model cannot run here.");
}

function modelsRunnerRow(saved, live) {
  const words = [el("div", { class: "set-k", text: t("Runner") }),
    el("div", { class: "set-note", text: modelRunnerWords(saved.runner) })];
  if (!live) return el("div", { class: "set-row set-models-runner" },
    [el("div", {}, words), el("span", { class: "set-model-current", text: MODEL_RUNNER_NAMES[saved.runner] || saved.runner })]);
  const segment = el("div", { class: "n3-seg", role: "radiogroup", "aria-label": t("Runner") });
  for (const runner of saved.runners || []) {
    const on = saved.runner === runner.id;
    const button = el("button", { type: "button", class: "theme-btn" + (on ? " active" : ""), role: "radio",
      "aria-checked": String(on), text: MODEL_RUNNER_NAMES[runner.id] || runner.id,
      title: modelRunnerWords(runner.id) });
    if (live && !on) {
      button.disabled = MODELS_BUSY;
      button.onclick = () => saveModels({ action: "runner", runner: runner.id });
    }
    segment.appendChild(button);
  }
  return el("div", { class: "set-row set-models-runner" }, [el("div", {}, words), segment]);
}

// The two one-click switches. Both say what they will do before they are pressed, including the runner
// change and the stage overrides they clear — a switch that quietly leaves one stage behind is a lie.
function modelsSwitchRow(saved) {
  const local = modelsLocalModel();
  const useLocal = el("button", { type: "button", class: "btn-act set-model-local", text: t("Use Ollama for every level"), disabled: !local || MODELS_BUSY });
  if (local) useLocal.onclick = () => saveModels({ action: "preset", name: "ollama", model: local });
  const useCloud = el("button", { type: "button", class: "btn-quiet", text: t("Use my cloud models"), disabled: MODELS_BUSY });
  useCloud.onclick = () => saveModels({ action: "preset", name: "cloud" });
  return el("div", { class: "set-models-switch" }, [
    el("div", { class: "set-model-switch-row" }, [useLocal, useCloud]),
    el("div", { class: "set-note", text: local
      ? t("Every level goes to {model} and the runner to ConnectOnion; stage overrides are cleared.", { model: local })
      : t("Ollama has no model here, so there is nothing local to switch to.") }),
    el("div", { class: "set-note", text: t("Cloud: every level goes back to the Codex defaults (Luna, and Sol for level 4 and investigation), the runner to Codex, and stage overrides are cleared.") })]);
}

// The local model a one-click switch picks, and the list the picker offers: first Ollama model by default.
function modelsLocalModel() {
  const ollama = (MODELS?.providers || []).find(provider => provider.provider === "ollama" && provider.reachable && provider.models.length);
  return ollama ? "ollama/" + ollama.models[0].id : "";
}

function modelsLevelRow(saved, row, live) {
  const key = modelKey(row);
  const overrides = Object.entries(saved.routes || {}).filter(([stage]) => (row.stages || []).includes(stage));
  const head = el("div", { class: "set-model-head" }, [
    el("div", { class: "set-model-level", text: row.level === "investigate" ? t("Investigation") : t(row.level) }),
    el("div", { class: "set-model-words", text: modelWords(row) })]);
  const box = el("div", { class: "set-model-row" }, [head]);
  for (const [stage, route] of overrides) {
    box.appendChild(el("div", { class: "set-model-override" },
      [el("span", { text: t("{stage} uses {run}", { stage: t(stage), run: route.run_on }) }),
        el("span", { class: "set-note", text: t(", the rest of {level} uses {model}", { level: t(row.level), model: row.model }) })]));
  }
  if (live) {
    const select = modelsSelect({ class: "model-select", "aria-label": t("Model for {level}", { level: t(row.level) }) },
                                 row.model, "");
    select.disabled = MODELS_BUSY;
    select.onchange = () => modelsChoose({ levels: { [key]: select.value } }, select.value, saved);
    box.appendChild(select);
    box.appendChild(modelsStagesBox(saved, row));
  }
  return box;
}

// One model chosen for a level or a stage: a local one cannot run on Codex or Claude Code, so the same
// click asks for the runner switch, which the note above the rows has already said.
function modelsChoose(body, model, saved) {
  if (modelIsLocal(model) && saved.runner !== "coai") body.runner = "coai";
  saveModels({ action: "save", ...body });
}

function modelsStagesBox(saved, row) {
  const details = el("details", { class: "set-model-stages" }, [el("summary", { text: t("Give one stage its own model") })]);
  for (const stage of row.stages || []) {
    const route = (saved.routes || {})[stage];
    const select = modelsSelect({ class: "model-stage-select", "aria-label": t("Model for {stage}", { stage: t(stage) }) },
                                 route ? route.model : "", t("Same as {level}", { level: t(row.level) }));
    select.disabled = MODELS_BUSY;
    select.onchange = () => {
      if (!select.value) return saveModels({ action: "save", clear_routes: [stage] });
      modelsChoose({ routes: { [stage]: select.value } }, select.value, saved);
    };
    details.appendChild(el("div", { class: "set-model-stage" }, [el("span", { text: t(stage) }), select]));
  }
  return details;
}

// The picker: options first, then its value, because a <select> refuses a value it does not hold yet.
function modelsSelect(attributes, current, blank) {
  const select = el("select", attributes);
  for (const option of modelsOptions(current, blank)) select.appendChild(option);
  if (current) select.value = current;
  return select;
}

// The options a picker offers: what the reachable providers hold, the runner's default (or the level's model,
// for a stage), and the saved value even when no provider lists it any more — a picker that hides the current
// choice says the wrong thing.
function modelsOptions(current, blank) {
  const options = blank
    ? [el("option", { value: "", text: blank })]
    : [el("option", { value: "default", text: t("The runner's default model") })];
  const known = new Set(options.map(option => option.value));
  // The Host's choices are what this runner can run, its own first (#3664); an older Host sends none.
  for (const choice of MODELS?.choices || []) {
    if (known.has(choice.id)) continue;
    known.add(choice.id);
    options.push(el("option", { value: choice.id, text: choice.id }));
  }
  if (!MODELS?.choices) for (const provider of MODELS?.providers || []) {
    if (!provider.reachable || !provider.models.length) continue;
    for (const model of provider.models) {
      const value = (provider.prefix || "") + model.id;
      if (known.has(value)) continue;
      known.add(value);
      options.push(el("option", { value, text: value }));
    }
  }
  if (current && !known.has(current)) options.push(el("option", { value: current, text: current }));
  return options;
}

// Every provider is listed, reachable or not: one that does not answer shows the command that connects it.
function modelsProviders(providers) {
  const box = el("div", { class: "set-models-providers" }, [el("div", { class: "set-k", text: t("Providers") })]);
  for (const provider of providers) {
    const state = provider.reachable ? t("{n} models", { n: provider.models.length })
      : provider.reason === "auth" ? t("the key was refused")
      : provider.connected ? t("nothing answers at {endpoint}", { endpoint: provider.endpoint }) : t("not connected");
    box.appendChild(el("div", { class: "set-model-provider" }, [
      el("span", { class: "set-model-provider-name", text: provider.provider }),
      el("span", { class: "set-model-provider-state", text: provider.reachable ? state : provider.endpoint + " · " + state }),
      provider.connect_command ? el("code", { class: "set-model-fix", text: provider.connect_command }) : null,
      provider.funding ? el("span", { class: "set-model-funding set-note", text: modelsFundingWords(provider.funding) }) : null]));
  }
  return box;
}

// Whose money a provider spends and, where it can be read, what is left (#3541, #3664).
function modelsFundingWords(funding) {
  const pays = t(funding.pays);
  if (typeof funding.balance_usd === "number") return t("{pays} · ${balance} left", { pays, balance: funding.balance_usd.toFixed(2) });
  if (funding.limit && typeof funding.limit.used_percent === "number") return t("{pays} · {used}% used", { pays, used: funding.limit.used_percent });
  return pays;
}

function modelsUndoRow() {
  const button = el("button", { type: "button", class: "btn-quiet set-model-undo", text: t("Undo the last model change"), disabled: MODELS_BUSY });
  button.onclick = () => saveModels({ action: "undo" });
  return el("div", { class: "set-row" }, [el("span", { class: "set-k", text: t("Undo") }), button]);
}

Object.assign(UI.zh, {
  "Models": "模型", "Runner": "运行者", "Providers": "提供方",
  "Runs its own model catalogue; a local model cannot run here.": "用它自己的模型目录，跑不了本地模型。",
  "Runs the models listed here, local ones included.": "跑这里列出的模型，包括本地模型。",
  "Which model runs each level. Choosing a local model (ollama/…) also switches the runner to ConnectOnion, because that is the loop that can run it.":
    "每一级用哪个模型。选本地模型（ollama/…）会同时把运行者切到 ConnectOnion，因为那是能跑它的循环。",
  "Use Ollama for every level": "全部用 Ollama", "Use my cloud models": "用我的云端模型",
  "Every level goes to {model} and the runner to ConnectOnion; stage overrides are cleared.": "五级全部换成 {model}，运行者切到 ConnectOnion；单阶段覆盖会清掉。",
  "Ollama has no model here, so there is nothing local to switch to.": "这里没有 Ollama 模型，没有可切的本地模型。",
  "Cloud: every level goes back to the Codex defaults (Luna, and Sol for level 4 and investigation), the runner to Codex, and stage overrides are cleared.":
    "云端：五级回到 Codex 默认（Luna，第 4 级和调查用 Sol），运行者回到 Codex，单阶段覆盖清掉。",
  "Give one stage its own model": "给某个阶段单独指定模型",
  "Same as {level}": "跟{level}一样", "The runner's default model": "运行者的默认模型",
  "Undo the last model change": "撤销上次模型改动", "Undo": "撤销",
  "A saved copy shows what REM runs on. Change it in the app.": "这是保存下来的副本，只显示 REM 在跑什么。要改请在应用里改。",
  "{n} models": "{n} 个模型", "not connected": "未连接", "the key was refused": "密钥被拒绝",
  "nothing answers at {endpoint}": "{endpoint} 没有响应",
  "Not saved": "没有保存", "Try again": "再试一次",
  "Reading the providers…": "正在读取提供方…",
  "{pays} · ${balance} left": "{pays} · 还剩 ${balance}", "{pays} · {used}% used": "{pays} · 已用 {used}%",
  "this Mac": "这台 Mac", "OpenOnion credits": "OpenOnion 额度",
  "The provider list could not be read; the saved mapping is above.": "读不到提供方列表；上面的映射是已保存的。",
  "Model for {level}": "{level}用的模型", "Model for {stage}": "{stage}用的模型",
  "{stage} uses {run}": "{stage} 用 {run}", ", the rest of {level} uses {model}": "，{level}的其余用 {model}",
  "{run} at {effort}": "{run}，{effort}",
  "level 1": "第 1 级", "level 2": "第 2 级", "level 3": "第 3 级", "level 4": "第 4 级", "Investigation": "调查",
  "minimal": "极简", "low": "低", "medium": "中", "high": "高", "xhigh": "很高", "max": "最高"
});

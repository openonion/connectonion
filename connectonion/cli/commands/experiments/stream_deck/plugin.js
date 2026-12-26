// The Stream Deck side of `co streamdeck` (#4366). The Stream Deck app runs this file with its own Node.js and talks to it
// over a local WebSocket. `co streamdeck` writes bindings.json; this file writes state.json. Neither writes the other's.
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const { folder } = JSON.parse(fs.readFileSync(path.join(__dirname, "folder.json"), "utf8"));
const BINDINGS = path.join(folder, "bindings.json");
const STATE = path.join(folder, "state.json");

const argument = (name) => process.argv[process.argv.indexOf(name) + 1];
const devices = new Map(JSON.parse(argument("-info")).devices.map((one) => [one.id, one]));
const keys = new Map(); // the app's name for a key -> { number, device }, for each key that is on screen now
const states = {}; // key number -> { state, exit }
const running = new Set(); // key numbers whose command has not ended
let shown = Date.now() / 1000; // `co streamdeck show` from before the app started is old news

const app = new WebSocket(`ws://127.0.0.1:${argument("-port")}`);
const send = (event, context, payload) => app.send(JSON.stringify({ event, context, payload }));
const bindings = () => (fs.existsSync(BINDINGS) ? JSON.parse(fs.readFileSync(BINDINGS, "utf8")) : {});

// Shapes as well as colors, for people who do not see every color, and no text, because fonts differ.
const PICTURES = {
  idle: ["#27272A", '<path d="M56 42l40 24-40 24z" fill="#FFF"/>'],
  working: ["#1D4ED8", '<g fill="#FFF"><circle cx="42" cy="66" r="9"/><circle cx="72" cy="66" r="9"/><circle cx="102" cy="66" r="9"/></g>'],
  waiting: ["#B45309", '<path d="M66 30h12v46H66zM66 86h12v12H66z" fill="#FFF"/>'],
  done: ["#15803D", '<path d="M44 66l20 20 38-42" fill="none" stroke="#FFF" stroke-width="12"/>'],
  failed: ["#B91C1C", '<path d="M50 44l44 44M94 44l-44 44" stroke="#FFF" stroke-width="12"/>'],
};

function draw() {
  const bound = bindings();
  for (const [context, { number }] of keys) {
    const [color, shape] = PICTURES[(bound[number] && states[number]?.state) || "idle"];
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144"><rect width="144" height="144" fill="${color}"/>${shape}</svg>`;
    send("setImage", context, { image: `data:image/svg+xml,${encodeURIComponent(svg)}` });
    send("setTitle", context, { title: bound[number] ? bound[number].label : `co ${number}` });
  }
  const seen = [...keys.values()].map(({ number, device }) => ({ key: number, device, ...states[number] }));
  fs.writeFileSync(`${STATE}.new`, JSON.stringify(seen));
  fs.renameSync(`${STATE}.new`, STATE);
}

function set(number, state, exit) {
  states[number] = { state, exit };
  draw();
}

function press(context, number) {
  const bound = bindings()[number];
  if (!bound || running.has(number)) return send("showAlert", context);
  const log = fs.openSync(path.join(folder, `${number}.log`), "w");
  const child = spawn(bound.run, {
    shell: true,
    cwd: bound.cwd,
    // An app has none of the terminal's settings, and its PATH does not hold co.
    env: { ...process.env, PATH: bound.path, AGENT_CONFIG_PATH: path.dirname(folder), CO_KEY: String(number) },
    stdio: ["ignore", log, log],
    windowsHide: true,
  });
  child.on("error", (error) => fs.writeSync(log, `${error}. Does the folder ${bound.cwd} still exist?`));
  child.on("close", (code) => {
    running.delete(number);
    fs.closeSync(log);
    set(number, code === 0 ? "done" : "failed", code);
  });
  running.add(number);
  set(number, "working");
}

const EVENTS = {
  deviceDidConnect: ({ device, deviceInfo }) => devices.set(device, { id: device, ...deviceInfo }),
  willAppear: ({ context, device, payload }) => {
    const { name, size } = devices.get(device);
    keys.set(context, { number: payload.coordinates.row * size.columns + payload.coordinates.column + 1, device: name });
    draw();
  },
  willDisappear: ({ context }) => {
    keys.delete(context);
    draw();
  },
  keyDown: ({ context }) => press(context, keys.get(context).number),
};

app.onopen = () => app.send(JSON.stringify({ event: argument("-registerEvent"), uuid: argument("-pluginUUID") }));
app.onmessage = ({ data }) => {
  const message = JSON.parse(data);
  EVENTS[message.event]?.(message);
};
app.onclose = () => process.exit();

fs.watchFile(BINDINGS, { interval: 300 }, () => {
  const bound = bindings();
  for (const number of Object.keys(states)) if (!bound[number]) delete states[number];
  const news = Object.entries(bound).filter(([, one]) => one.shown?.at > shown);
  for (const [number, one] of news) states[number] = { ...states[number], state: one.shown.state };
  shown = Math.max(shown, ...news.map(([, one]) => one.shown.at));
  draw();
});

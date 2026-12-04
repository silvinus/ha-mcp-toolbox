// Claude routines: runs Claude Code headless (`claude -p`) on a schedule, one
// routine at a time, and serves a small status page through HA ingress.
//
// Everything personal lives in the add-on config folder (/config, i.e.
// /addon_configs/<slug>/ on the host), never in this image:
//   /config/routines/routines.json   schedule (see DOCS.md)
//   /config/routines/CONTEXT.md      optional, prepended to every prompt
//   /config/routines/mcp.json        optional MCP servers (Claude Code format)
//   /config/routines/<name>/SKILL.md prompt of each routine
//   /config/logs/                    one log file per run

import http from "node:http";
import { spawn } from "node:child_process";
import { promises as fsp, existsSync, readFileSync, writeFileSync, mkdirSync, createWriteStream } from "node:fs";
import path from "node:path";

const CONFIG_DIR = "/config";
const ROUTINES_DIR = path.join(CONFIG_DIR, "routines");
const ROUTINES_FILE = path.join(ROUTINES_DIR, "routines.json");
const CONTEXT_FILE = path.join(ROUTINES_DIR, "CONTEXT.md");
const MCP_FILE = path.join(ROUTINES_DIR, "mcp.json");
const LOG_DIR = path.join(CONFIG_DIR, "logs");
const STATE_FILE = "/data/state.json";
const PORT = 8099;
const INGRESS_IP = "172.30.32.2";
const KEEP_LOGS_PER_ROUTINE = 40;
const MAX_UPLOAD = 5 * 1024 * 1024;
const HA_API = "http://supervisor/core/api";

const env = process.env;
const DEFAULT_TIMEOUT_MIN = Number(env.ROUTINES_TIMEOUT_MIN) || 30;
const BASE_TOOLS = ["Read", "Write", "Edit", "Glob", "Grep", "Bash(ha:*)", "Bash(jq:*)", "Bash(date:*)"];

const log = (...a) => console.log(new Date().toISOString(), "[claude-routines]", ...a);

// ---------- cron (5 fields: minute hour day-of-month month day-of-week) ----------

function parseField(field, min, max) {
  const values = new Set();
  for (const part of field.split(",")) {
    const [range, stepText] = part.split("/");
    const step = stepText === undefined ? 1 : Number(stepText);
    let lo, hi;
    if (range === "*") [lo, hi] = [min, max];
    else if (range.includes("-")) [lo, hi] = range.split("-").map(Number);
    else {
      lo = Number(range);
      hi = stepText === undefined ? lo : max;
    }
    if (![lo, hi, step].every(Number.isInteger) || lo < min || hi > max || lo > hi || step < 1) {
      throw new Error(`champ cron invalide : « ${field} »`);
    }
    for (let v = lo; v <= hi; v += step) values.add(v);
  }
  return values;
}

export function parseCron(expr) {
  const f = String(expr).trim().split(/\s+/);
  if (f.length !== 5) throw new Error(`cron à 5 champs attendu : « ${expr} »`);
  const dow = parseField(f[4], 0, 7);
  if (dow.has(7)) dow.add(0);
  return {
    minute: parseField(f[0], 0, 59),
    hour: parseField(f[1], 0, 23),
    dom: parseField(f[2], 1, 31),
    month: parseField(f[3], 1, 12),
    dow,
    domAny: f[2] === "*",
    dowAny: f[4] === "*",
  };
}

export function cronMatches(c, d) {
  if (!c.minute.has(d.getMinutes()) || !c.hour.has(d.getHours()) || !c.month.has(d.getMonth() + 1)) return false;
  const dom = c.dom.has(d.getDate());
  const dow = c.dow.has(d.getDay());
  if (c.domAny || c.dowAny) return dom && dow;
  return dom || dow; // classic cron: either restricted day field matches
}

function nextRun(c, from = new Date()) {
  const d = new Date(from);
  d.setSeconds(0, 0);
  for (let i = 0; i < 60 * 24 * 32; i++) {
    d.setMinutes(d.getMinutes() + 1);
    if (cronMatches(c, d)) return d;
  }
  return null;
}

// ---------- routines.json ----------

function loadRoutines() {
  if (!existsSync(ROUTINES_FILE)) return { routines: [], error: null };
  try {
    const raw = JSON.parse(readFileSync(ROUTINES_FILE, "utf8"));
    const list = Array.isArray(raw) ? raw : raw.routines;
    if (!Array.isArray(list)) throw new Error("clé « routines » (liste) attendue");
    const routines = list.map((r, i) => {
      if (!r || typeof r.name !== "string" || !/^[\w.-]+$/.test(r.name)) throw new Error(`routine n°${i + 1} : « name » invalide`);
      return {
        name: r.name,
        cron: r.cron ?? null,
        parsed: r.cron ? parseCron(r.cron) : null,
        prompt: r.prompt ?? `${r.name}/SKILL.md`,
        enabled: r.enabled !== false,
        ifState: r.if_state ?? null,
        timeoutMin: Number(r.timeout_minutes) || DEFAULT_TIMEOUT_MIN,
        model: r.model || env.ROUTINES_MODEL || "",
        allowedTools: Array.isArray(r.allowed_tools) ? r.allowed_tools : null,
        extraTools: Array.isArray(r.extra_tools) ? r.extra_tools : [],
        cwd: r.cwd || CONFIG_DIR,
        notifyOnSuccess: r.notify_on_success === true,
      };
    });
    return { routines, error: null };
  } catch (err) {
    return { routines: [], error: `routines.json : ${err.message}` };
  }
}

function mcpServerNames() {
  if (!existsSync(MCP_FILE)) return [];
  try {
    return Object.keys(JSON.parse(readFileSync(MCP_FILE, "utf8")).mcpServers ?? {});
  } catch {
    return [];
  }
}

function stripFrontMatter(text) {
  return text.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n/, "");
}

function buildPrompt(r, reason) {
  const file = path.resolve(ROUTINES_DIR, r.prompt);
  if (!file.startsWith(ROUTINES_DIR + path.sep)) throw new Error(`prompt hors de ${ROUTINES_DIR}`);
  const body = stripFrontMatter(readFileSync(file, "utf8"));
  const context = existsSync(CONTEXT_FILE) ? readFileSync(CONTEXT_FILE, "utf8").trim() + "\n\n" : "";
  const now = new Date().toLocaleString("fr-FR", { dateStyle: "full", timeStyle: "short" });
  const header =
    `Routine « ${r.name} », lancée automatiquement le ${now} (${reason}) par l'app Home Assistant « Claude routines ». ` +
    `Personne ne lit cette session en direct : ne pose pas de question, va au bout de ce qui peut l'être, ` +
    `puis termine par un compte rendu bref (il est enregistré dans le journal).\n\n`;
  return header + context + body;
}

// ---------- state ----------

let state = { last: {} };
try {
  state = JSON.parse(readFileSync(STATE_FILE, "utf8"));
  state.last ??= {};
} catch {}
const saveState = () => writeFileSync(STATE_FILE, JSON.stringify(state, null, 1));

const queue = []; // [{ name, reason }]
let running = null; // { name, reason, started, child }

function enqueue(name, reason) {
  if (running?.name === name || queue.some((q) => q.name === name)) return false;
  queue.push({ name, reason });
  void pump();
  return true;
}

async function pump() {
  if (running || queue.length === 0) return;
  const item = queue.shift();
  try {
    await execute(item);
  } catch (err) {
    log(`erreur interne sur ${item.name} :`, err);
  } finally {
    running = null;
    void publishSensor();
    void pump();
  }
}

// ---------- Home Assistant ----------

async function haFetch(pathname, init = {}) {
  if (!env.SUPERVISOR_TOKEN) throw new Error("SUPERVISOR_TOKEN absent");
  const res = await fetch(`${HA_API}/${pathname}`, {
    ...init,
    headers: { Authorization: `Bearer ${env.SUPERVISOR_TOKEN}`, "Content-Type": "application/json", ...(init.headers ?? {}) },
    signal: AbortSignal.timeout(15_000),
  });
  if (!res.ok) throw new Error(`HA ${res.status} sur ${pathname}`);
  return res.json();
}

async function stateAllows(cond) {
  if (!cond) return true;
  try {
    const s = await haFetch(`states/${cond.entity}`);
    if (Array.isArray(cond.in)) return cond.in.includes(s.state);
    if (cond.equals !== undefined) return s.state === String(cond.equals);
    if (Array.isArray(cond.not_in)) return !cond.not_in.includes(s.state);
    return true;
  } catch (err) {
    log(`condition ${cond.entity} illisible (${err.message}) : routine sautée`);
    return false;
  }
}

async function notify(title, message) {
  if (!env.NOTIFY_SERVICE) return;
  try {
    await haFetch(`services/notify/${env.NOTIFY_SERVICE}`, {
      method: "POST",
      body: JSON.stringify({ title, message: message.slice(0, 900), data: { tag: "claude_routines", group: "claude_routines" } }),
    });
  } catch (err) {
    log("notification impossible :", err.message);
  }
}

async function publishSensor() {
  const { routines } = loadRoutines();
  const attrs = {};
  for (const r of routines) {
    const l = state.last[r.name];
    attrs[r.name] = {
      enabled: r.enabled,
      next: r.enabled && r.parsed ? nextRun(r.parsed)?.toISOString() ?? null : null,
      last_end: l?.ended ?? null,
      last_ok: l ? l.ok : null,
    };
  }
  try {
    await haFetch("states/sensor.claude_routines", {
      method: "POST",
      body: JSON.stringify({
        state: running ? `en cours : ${running.name}` : "inactif",
        attributes: { friendly_name: "Claude routines", icon: "mdi:robot-outline", routines: attrs },
      }),
    });
  } catch {}
}

// ---------- running a routine ----------

const stamp = (d) =>
  `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(d.getDate()).padStart(2, "0")}-` +
  `${String(d.getHours()).padStart(2, "0")}${String(d.getMinutes()).padStart(2, "0")}${String(d.getSeconds()).padStart(2, "0")}`;

async function pruneLogs(name) {
  const files = (await fsp.readdir(LOG_DIR)).filter((f) => f.startsWith(`${name}-`) && f.endsWith(".log")).sort();
  for (const f of files.slice(0, Math.max(0, files.length - KEEP_LOGS_PER_ROUTINE))) await fsp.rm(path.join(LOG_DIR, f));
}

async function execute({ name, reason }) {
  const r = loadRoutines().routines.find((x) => x.name === name);
  if (!r) return;
  const started = new Date();
  const logName = `${name}-${stamp(started)}.log`;
  const out = createWriteStream(path.join(LOG_DIR, logName));
  running = { name, reason, started: started.toISOString() };
  void publishSensor();
  log(`début ${name} (${reason})`);

  let tail = "";
  const keep = (chunk) => {
    tail = (tail + chunk).slice(-4000);
  };
  let finished = false;
  const finish = async (ok, exitInfo) => {
    if (finished) return; // "error" and "close" can both fire
    finished = true;
    const ended = new Date();
    out.end(`\n--- fin ${ended.toISOString()} · ${exitInfo} · ${Math.round((ended - started) / 1000)} s ---\n`);
    state.last[name] = { reason, started: started.toISOString(), ended: ended.toISOString(), ok, exit: exitInfo, log: logName, result: tail.trim().slice(-3000) };
    saveState();
    log(`fin ${name} : ${exitInfo}`);
    await pruneLogs(name).catch(() => {});
    if (!ok) await notify(`⚠️ Routine ${name} en échec`, `${exitInfo}\n${tail.trim().slice(-600)}`);
    else if (r.notifyOnSuccess) await notify(`✅ Routine ${name}`, tail.trim().slice(-600));
  };

  let prompt;
  try {
    if (!env.CLAUDE_CODE_OAUTH_TOKEN) throw new Error("option claude_oauth_token vide");
    prompt = buildPrompt(r, reason);
  } catch (err) {
    out.write(`Impossible de lancer : ${err.message}\n`);
    keep(err.message);
    await finish(false, err.message);
    return;
  }

  const tools = [...(r.allowedTools ?? [...BASE_TOOLS, ...mcpServerNames().map((n) => `mcp__${n}`)]), ...r.extraTools];
  const args = ["-p", "--output-format", "text"];
  if (existsSync(MCP_FILE)) args.push("--mcp-config", MCP_FILE, "--strict-mcp-config");
  if (r.model) args.push("--model", r.model);
  args.push("--allowedTools", ...tools);
  out.write(`=== ${name} · ${started.toISOString()} · ${reason}\n=== outils : ${tools.join(" ")}\n\n`);

  await new Promise((resolve) => {
    const child = spawn("claude", args, {
      cwd: existsSync(r.cwd) ? r.cwd : CONFIG_DIR,
      env: { ...env, PATH: `/usr/local/bin:${env.PATH ?? "/usr/bin:/bin"}` },
      stdio: ["pipe", "pipe", "pipe"],
    });
    running.child = child;
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      child.kill("SIGTERM");
      setTimeout(() => child.kill("SIGKILL"), 10_000).unref();
    }, r.timeoutMin * 60_000);
    child.stdout.on("data", (b) => {
      out.write(b);
      keep(b.toString());
    });
    child.stderr.on("data", (b) => {
      out.write(b);
      keep(b.toString());
    });
    child.on("error", async (err) => {
      clearTimeout(timer);
      await finish(false, `lancement impossible : ${err.message}`);
      resolve();
    });
    child.on("close", async (code, signal) => {
      clearTimeout(timer);
      const info = timedOut ? `délai de ${r.timeoutMin} min dépassé` : signal ? `arrêtée (${signal})` : `code ${code}`;
      await finish(!timedOut && code === 0, info);
      resolve();
    });
    child.stdin.end(prompt);
  });
}

// ---------- scheduler ----------

let lastMinute = "";
async function tick() {
  const now = new Date();
  const key = `${now.getFullYear()}-${now.getMonth()}-${now.getDate()} ${now.getHours()}:${now.getMinutes()}`;
  if (key === lastMinute) return;
  lastMinute = key;
  const { routines, error } = loadRoutines();
  if (error && now.getMinutes() === 0) log(error);
  for (const r of routines) {
    if (!r.enabled || !r.parsed || !cronMatches(r.parsed, now)) continue;
    if (await stateAllows(r.ifState)) enqueue(r.name, "planning");
  }
  if (now.getMinutes() % 15 === 0) void publishSensor();
}

// ---------- ingress HTTP ----------

function send(res, status, body, type = "application/json; charset=utf-8") {
  res.writeHead(status, { "Content-Type": type, "Cache-Control": "no-store" });
  res.end(typeof body === "string" || Buffer.isBuffer(body) ? body : JSON.stringify(body));
}

function safeConfigPath(rel) {
  const p = path.resolve(CONFIG_DIR, decodeURIComponent(rel));
  if (p !== CONFIG_DIR && !p.startsWith(CONFIG_DIR + path.sep)) throw new Error("chemin hors de /config");
  return p;
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on("data", (c) => {
      size += c.length;
      if (size > MAX_UPLOAD) {
        reject(new Error("fichier trop gros"));
        req.destroy();
      } else chunks.push(c);
    });
    req.on("end", () => resolve(Buffer.concat(chunks)));
    req.on("error", reject);
  });
}

function statusJson() {
  const { routines, error } = loadRoutines();
  return {
    now: new Date().toISOString(),
    tz: env.TZ,
    token: Boolean(env.CLAUDE_CODE_OAUTH_TOKEN),
    mcp: mcpServerNames(),
    error,
    running: running ? { name: running.name, reason: running.reason, started: running.started } : null,
    queue: queue.map((q) => q.name),
    routines: routines.map((r) => ({
      name: r.name,
      cron: r.cron,
      enabled: r.enabled,
      if_state: r.ifState,
      next: r.enabled && r.parsed ? nextRun(r.parsed)?.toISOString() ?? null : null,
      last: state.last[r.name] ?? null,
    })),
  };
}

const server = http.createServer(async (req, res) => {
  const ip = (req.socket.remoteAddress ?? "").replace(/^::ffff:/, "");
  if (ip !== INGRESS_IP && ip !== "127.0.0.1") return send(res, 403, { error: "ingress uniquement" });
  const url = new URL(req.url, "http://x");
  const p = url.pathname;
  try {
    if (req.method === "GET" && (p === "/" || p === "/index.html")) {
      return send(res, 200, readFileSync(new URL("./index.html", import.meta.url)), "text/html; charset=utf-8");
    }
    if (req.method === "GET" && p === "/api/status") return send(res, 200, statusJson());
    let m;
    if (req.method === "POST" && (m = p.match(/^\/api\/run\/([\w.-]+)$/))) {
      if (!loadRoutines().routines.some((r) => r.name === m[1])) return send(res, 404, { error: "routine inconnue" });
      return send(res, 200, { queued: enqueue(m[1], "lancée à la main") });
    }
    if (req.method === "POST" && (m = p.match(/^\/api\/stop\/([\w.-]+)$/))) {
      if (running?.name !== m[1] || !running.child) return send(res, 409, { error: "pas en cours" });
      running.child.kill("SIGTERM");
      return send(res, 200, { stopping: true });
    }
    if (req.method === "GET" && (m = p.match(/^\/api\/logs\/([\w.-]+)$/))) {
      const files = (await fsp.readdir(LOG_DIR)).filter((f) => f.startsWith(`${m[1]}-`) && f.endsWith(".log")).sort().reverse();
      return send(res, 200, files);
    }
    if (req.method === "GET" && (m = p.match(/^\/api\/log\/([\w.-]+\.log)$/))) {
      return send(res, 200, await fsp.readFile(path.join(LOG_DIR, m[1])), "text/plain; charset=utf-8");
    }
    if ((m = p.match(/^\/api\/files\/(.+)$/))) {
      const file = safeConfigPath(m[1]);
      if (req.method === "GET") {
        const st = await fsp.stat(file);
        if (st.isDirectory()) return send(res, 200, await fsp.readdir(file));
        return send(res, 200, await fsp.readFile(file), "application/octet-stream");
      }
      if (req.method === "PUT") {
        const body = await readBody(req);
        await fsp.mkdir(path.dirname(file), { recursive: true });
        await fsp.writeFile(file, body);
        return send(res, 200, { written: path.relative(CONFIG_DIR, file), bytes: body.length });
      }
      if (req.method === "DELETE") {
        await fsp.rm(file);
        return send(res, 200, { deleted: path.relative(CONFIG_DIR, file) });
      }
    }
    return send(res, 404, { error: "introuvable" });
  } catch (err) {
    return send(res, err.code === "ENOENT" ? 404 : 400, { error: err.message });
  }
});

// ---------- start ----------

mkdirSync(ROUTINES_DIR, { recursive: true });
mkdirSync(LOG_DIR, { recursive: true });
if (!existsSync(ROUTINES_FILE)) {
  writeFileSync(ROUTINES_FILE, JSON.stringify({ routines: [] }, null, 2) + "\n");
}
server.listen(PORT, () => {
  const { routines, error } = loadRoutines();
  log(`prêt sur ${PORT} · ${routines.length} routine(s)${error ? ` · ${error}` : ""}`);
});
setInterval(() => void tick(), 10_000);
void publishSensor();

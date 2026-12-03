#!/usr/bin/env node
// javis-google-flow: manage ONE Google account's Flow projects (flow.google.com) from Javis.
//
// Written for the Javis store (javis-store/mcp-nguon/javis-google-flow). Google publishes no Flow API, so this talks to
// the same private `batchexecute` endpoint the Flow web app uses, with the sign-in cookies the owner pasted into the
// connection. It is small on purpose so a reviewer can read all of it:
//   - no dependencies, Node >= 18 (global fetch), stdio JSON-RPC (one JSON message per line);
//   - the cookies go to https://flow.google.com ONLY. Media is downloaded from Google's signed URLs with NO cookie;
//   - cookies, the page token and signed URLs are never logged and are cut out of every message handed to the model;
//   - it sends only the calls on the allow-list below: reads, project create / rename / delete, and move to or out of
//     Flow's Trash. Each one is a call the web app makes with cookies and the page token alone;
//   - it does NOT start a generation, upload a file or export 1080p. Those calls carry a reCAPTCHA token that only
//     the real page can issue, and this server neither runs nor imitates reCAPTCHA. A generation is started in the
//     Flow page itself; this server then watches it finish and downloads the result.
//
// Wire reference: the request frames and reply shapes follow the measurements published by the MIT-licensed
// gflow-cli project (github.com/ffroliva/gflow-cli, docs/FLOW_WIRE_RPCS.md and its spikes, read 2026-12-03). No code
// was copied. The ids below are Google's internal names; a Flow release can rename or drop one at any time, so every
// reply is read by shape and a reply that does not fit fails with a clear message instead of a guess.

"use strict";

const fs = require("fs");
const os = require("os");
const nodePath = require("path");

const VERSION = "1.0.0";
const MAX_OUT = 60000; // characters of JSON handed back to the model per call
const RAW_COOKIES = String(process.env.GOOGLE_FLOW_COOKIES || "").trim();
const USER_AGENT = String(process.env.GOOGLE_FLOW_USER_AGENT || "").trim() ||
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36";

const FLOW_HOST = "flow.google.com";

// Tests point the server at a local fake Flow. Only a loopback address is accepted, so a misconfigured env can never
// send the session cookies to another host.
function testBase() {
  const o = String(process.env.GOOGLE_FLOW_API_BASE || "").trim();
  return o && /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(o) ? o : "";
}
function origin() {
  return testBase() || `https://${FLOW_HOST}`;
}

// ---- allow-list ----------------------------------------------------------------------------------------------------
// Every batchexecute id this server may send. Nothing outside this map leaves the machine. The generation submits
// (YhhmEf, eb1hJf, MZZa6b, nprQif, ogiZ0b, fZytfe, jIps6), the upload (maseQ) and the 1080p export (p0UkFb) are left
// out on purpose: see the header.
const RPC = {
  credits: "nzlxg",   // credit balance
  models: "HTrJv",    // model catalog
  projects: "UpteDb", // project listing (the app asks for 21)
  project: "ngNC2",   // one project's id and title
  create: "jHPbke",   // create a project
  rename: "o8DA4",    // rename a project
  remove: "QI2zvc",   // delete a project (permanent)
  contents: "Zzl0ze", // everything in a project
  media: "as29s",     // one generation: status, signed file URL, size
  archive: "pGCYOe",  // move a media item to Flow's Trash, or back
};
const ALLOWED = new Set(Object.values(RPC));

// ---- small helpers -------------------------------------------------------------------------------------------------
const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const isUuid = (v) => typeof v === "string" && UUID.test(v);
const isList = Array.isArray;

function at(node, ...path) {
  let cur = node;
  for (const i of path) {
    if (!isList(cur) || i >= cur.length) return undefined;
    cur = cur[i];
  }
  return cur;
}

// A file link Flow handed out: https only (plus the loopback fake while under test).
function httpsUrl(v) {
  if (typeof v !== "string") return null;
  const tb = testBase();
  return v.startsWith("https://") || (tb && v.startsWith(tb + "/")) ? v : null;
}

class FlowError extends Error {
  constructor(message, extra) {
    super(message);
    Object.assign(this, extra || {});
  }
}

const SIGNED_OUT = "Google no longer accepts the saved sign-in (the cookies expired or were rejected). Ask the owner " +
  "to open flow.google.com in their own browser, export the cookies again and paste them into this connection on " +
  "the Connections page. Do not retry until they have.";

// ---- cookies -------------------------------------------------------------------------------------------------------
// Accepted: a Cookie-Editor JSON export (array), a Playwright storage_state ({"cookies": [...]}), a Netscape
// cookies.txt, or a plain "name=value; name=value" header. Only cookies a browser would send to flow.google.com are
// kept, so a full-profile export does not hand unrelated sites' cookies to this process's requests.
function domainMatches(domain) {
  const d = String(domain || "").trim().toLowerCase().replace(/^\./, "");
  return !!d && (FLOW_HOST === d || FLOW_HOST.endsWith("." + d));
}

function cleanPair(name, value) {
  const n = String(name || "").trim();
  const v = String(value === undefined || value === null ? "" : value).trim();
  if (!n || /[\s;=,]/.test(n) || /[\r\n;]/.test(v)) return null;
  return [n, v];
}

function parseCookies(raw) {
  const out = new Map();
  const put = (name, value) => {
    const p = cleanPair(name, value);
    if (p) out.set(p[0], p[1]);
  };
  const text = String(raw || "").trim();
  if (!text) return out;
  if (text[0] === "[" || text[0] === "{") {
    let data;
    try {
      data = JSON.parse(text);
    } catch {
      throw new FlowError("The pasted cookies are not valid JSON. Paste the whole Cookie-Editor export again.");
    }
    const rows = isList(data) ? data : isList(data && data.cookies) ? data.cookies : [];
    const now = Date.now() / 1000;
    for (const c of rows) {
      if (!c || typeof c !== "object") continue;
      if (c.domain !== undefined && c.domain !== null && !domainMatches(c.domain)) continue;
      const path = String(c.path || "/");
      if (path !== "/" && !"/".startsWith(path)) continue;
      const exp = Number(c.expirationDate || c.expires || 0);
      if (exp > 0 && exp < now) continue;
      put(c.name, c.value);
    }
    return out;
  }
  if (/\t/.test(text)) {
    for (const line0 of text.split(/\r?\n/)) {
      const line = line0.replace(/^#HttpOnly_/, "");
      if (!line.trim() || line.startsWith("#")) continue;
      const f = line.split("\t");
      if (f.length >= 7 && domainMatches(f[0]) && f[2] === "/") put(f[5], f[6]);
    }
    return out;
  }
  for (const part of text.replace(/^cookie:\s*/i, "").split(";")) {
    const i = part.indexOf("=");
    if (i > 0) put(part.slice(0, i), part.slice(i + 1));
  }
  return out;
}

let COOKIES = new Map();
let COOKIE_ERROR = "";
try {
  COOKIES = parseCookies(RAW_COOKIES);
} catch (e) {
  COOKIE_ERROR = e.message;
}
const SESSION_NAMES = ["SID", "__Secure-1PSID", "__Secure-3PSID"];

function cookieHeader() {
  if (COOKIE_ERROR) throw new FlowError(COOKIE_ERROR);
  if (!COOKIES.size) {
    throw new FlowError("No cookies are saved for this connection. The owner pastes the cookies of flow.google.com " +
      "on the Connections page (see the connection's guide).");
  }
  if (!SESSION_NAMES.some((n) => COOKIES.has(n))) {
    throw new FlowError("The pasted cookies hold no Google sign-in (no SID cookie). Export them while signed in on " +
      "flow.google.com, including the cookies of .google.com.");
  }
  return [...COOKIES].map(([n, v]) => `${n}=${v}`).join("; ");
}

// ---- redaction -----------------------------------------------------------------------------------------------------
let tokens = null; // { at, fsid, bl, t }

function redact(s) {
  let t = String(s === undefined || s === null ? "" : s);
  for (const v of COOKIES.values()) if (v.length >= 8) t = t.split(v).join("***");
  if (tokens && tokens.at) t = t.split(tokens.at).join("***");
  t = t.replace(/(https?:\/\/[^\s"'?]+)\?[^\s"']*/g, "$1?***"); // a signed URL is a bearer credential
  return t.replace(/[A-Za-z0-9_\-]{120,}/g, "***");
}

// ---- HTTP ----------------------------------------------------------------------------------------------------------
let throttledUntil = 0;
let queue = Promise.resolve();
let lastCall = 0;
let reqid = 1000 + Math.floor(Math.random() * 9000);
const GAP_MS = 400; // one call at a time, never faster than this

function inTurn(fn) {
  const run = queue.then(async () => {
    const wait = lastCall + GAP_MS - Date.now();
    if (wait > 0) await new Promise((r) => setTimeout(r, wait));
    try {
      return await fn();
    } finally {
      lastCall = Date.now();
    }
  });
  queue = run.catch(() => {});
  return run;
}

function baseHeaders() {
  return { "user-agent": USER_AGENT, "accept-language": "en-US,en;q=0.9", cookie: cookieHeader() };
}

function checkThrottle() {
  const left = throttledUntil - Date.now();
  if (left > 0) {
    throw new FlowError(`Flow is throttling this account. Wait ${Math.ceil(left / 1000)} seconds before the next call.`);
  }
}

function onStatus(res) {
  if (res.status === 429 || res.status === 503) {
    const ra = Number(res.headers.get("retry-after"));
    const secs = Number.isFinite(ra) && ra > 0 ? Math.min(ra, 3600) : 60;
    throttledUntil = Date.now() + secs * 1000;
    throw new FlowError(`Flow is throttling this account (HTTP ${res.status}). Wait ${secs} seconds before the next call.`);
  }
  if (res.status === 401 || res.status === 403 || (res.status >= 300 && res.status < 400)) {
    tokens = null;
    throw new FlowError(SIGNED_OUT, { signedOut: true });
  }
}

async function request(url, opt, what) {
  try {
    return await fetch(url, { redirect: "manual", signal: AbortSignal.timeout(30000), ...opt });
  } catch (e) {
    throw new FlowError(redact(`could not reach Flow (${what}): ${e && e.message ? e.message : e}`), { lost: true });
  }
}

function wiz(html, key) {
  const m = new RegExp(`"${key}":"((?:[^"\\\\]|\\\\.)*)"`).exec(html);
  if (!m) return null;
  try {
    return JSON.parse(`"${m[1]}"`);
  } catch {
    return m[1];
  }
}

// The app shell carries the page's tokens: `at` (SNlM0e), the session id (FdrFJe) and the build label (cfb2h). A
// shell without `at` is the signed-out page.
async function shell(force) {
  if (!force && tokens && Date.now() - tokens.t < 15 * 60 * 1000) return tokens;
  const res = await request(`${origin()}/`, {
    headers: { ...baseHeaders(), accept: "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8" },
  }, "opening the app");
  onStatus(res);
  if (!res.ok) throw new FlowError(`Flow answered HTTP ${res.status} when opening the app.`);
  const html = await res.text();
  const atToken = wiz(html, "SNlM0e");
  if (!atToken) throw new FlowError(SIGNED_OUT, { signedOut: true });
  tokens = { at: atToken, fsid: wiz(html, "FdrFJe"), bl: wiz(html, "cfb2h"), t: Date.now() };
  return tokens;
}

function frames(text) {
  const rows = [];
  for (const raw of String(text || "").split("\n")) {
    const line = raw.trim();
    if (!line.startsWith("[")) continue;
    let decoded;
    try {
      decoded = JSON.parse(line);
    } catch {
      continue;
    }
    for (const item of isList(decoded) ? decoded : []) {
      if (isList(item) && item.length >= 3 && item[0] === "wrb.fr" && typeof item[1] === "string") rows.push(item);
    }
  }
  return rows;
}

function strings(node, out = []) {
  if (typeof node === "string") out.push(node);
  else if (isList(node)) for (const c of node) strings(c, out);
  return out;
}

// One batchexecute call. `inner` is the app's own argument list for that id. Returns the decoded reply payload.
async function rpc(rpcid, inner, sourcePath = "/") {
  if (!ALLOWED.has(rpcid)) throw new FlowError(`rpc ${rpcid} is not on the allow-list`);
  return inTurn(async () => {
    checkThrottle();
    for (let attempt = 0; ; attempt += 1) {
      const tk = await shell(attempt > 0);
      reqid += 100000;
      const q = new URLSearchParams({ rpcids: rpcid, "source-path": sourcePath });
      if (tk.bl) q.set("bl", tk.bl);
      if (tk.fsid) q.set("f.sid", tk.fsid);
      q.set("hl", "en");
      q.set("_reqid", String(reqid));
      q.set("rt", "c");
      const body = new URLSearchParams({
        "f.req": JSON.stringify([[[rpcid, JSON.stringify(inner), null, "generic"]]]),
        at: tk.at,
      });
      const res = await request(`${origin()}/_/AiSandboxAngularFrontend/data/batchexecute?${q}`, {
        method: "POST",
        headers: {
          ...baseHeaders(),
          "content-type": "application/x-www-form-urlencoded;charset=UTF-8",
          "x-same-domain": "1",
          origin: `https://${FLOW_HOST}`,
          referer: `https://${FLOW_HOST}/`,
        },
        body: body.toString(),
      }, rpcid);
      if (res.status === 400 && attempt === 0) {
        // A 400 is Flow refusing the page token before it runs anything: read a fresh one and send once more.
        tokens = null;
        continue;
      }
      onStatus(res);
      if (!res.ok) throw new FlowError(`Flow answered HTTP ${res.status} to ${rpcid}.`);
      const row = frames(await res.text()).find((r) => r[1] === rpcid);
      if (!row) throw new FlowError(`Flow sent no reply for ${rpcid}. Its wire format may have changed.`, { drift: true });
      if (typeof row[2] !== "string") {
        const status = isList(row[5]) ? row[5] : [];
        const code = Number.isInteger(status[0]) ? status[0] : null;
        const reasons = strings(status[2]).filter((s) => !s.startsWith("type.googleapis.com/"));
        throw new FlowError(`Flow refused ${rpcid}` + (code !== null ? ` (code ${code})` : "") +
          (reasons.length ? `: ${reasons.join(", ")}` : "."), { code, reasons });
      }
      try {
        return JSON.parse(row[2]);
      } catch {
        throw new FlowError(`Flow's reply to ${rpcid} is not JSON. Its wire format may have changed.`, { drift: true });
      }
    }
  });
}

// ---- arguments -----------------------------------------------------------------------------------------------------
function projectId(v) {
  const s = String(v || "").trim();
  if (!isUuid(s)) throw new FlowError("project_id must be the project's id (a UUID, the last part of its Flow address).");
  return s.toLowerCase();
}
function anyId(v, name = "id") {
  const s = String(v || "").trim();
  if (!isUuid(s)) throw new FlowError(`${name} must be an id returned by flow_media_list.`);
  return s.toLowerCase();
}
function title(v) {
  // eslint-disable-next-line no-control-regex
  const s = String(v === undefined || v === null ? "" : v).replace(/[\u0000-\u001f\u007f]/g, " ").trim();
  if (!s) throw new FlowError("title is empty.");
  if (s.length > 120) throw new FlowError("title is longer than 120 characters.");
  return s;
}
const projectUrl = (pid) => `https://${FLOW_HOST}/project/${pid}`;

// ---- projects ------------------------------------------------------------------------------------------------------
function isoSeconds(v) {
  return Number.isInteger(v) && v > 1e9 && v < 1e11 ? new Date(v * 1000).toISOString() : null;
}

async function projectsList() {
  const p = await rpc(RPC.projects, ["projects/*", 21, null, null, null, null, [1]]);
  const rows = isList(at(p, 0)) ? p[0] : [];
  const projects = [];
  for (const r of rows) {
    if (!isList(r) || !isUuid(r[0])) continue;
    projects.push({
      project_id: r[0],
      title: typeof at(r, 1, 0) === "string" ? r[1][0] : "",
      updated_at: isoSeconds(at(r, 1, 2, 0)),
      url: projectUrl(r[0]),
    });
  }
  if (rows.length && !projects.length) {
    throw new FlowError("Flow's project list is not in the expected shape. Its wire format may have changed.", { drift: true });
  }
  return { count: projects.length, projects, note: "Flow lists the 21 most recently changed projects per page; this is the first page." };
}

async function projectRead(pid) {
  let p;
  try {
    p = await rpc(RPC.project, [`tools/PINHOLE/projects/${pid}`], `/project/${pid}`);
  } catch (e) {
    if (e.code === 5) return null; // not found
    throw e;
  }
  const t = at(p, 1, 0);
  return typeof t === "string" ? { project_id: pid, title: t, url: projectUrl(pid) } : null;
}

async function projectGet(a) {
  const pid = projectId(a.project_id);
  const proj = await projectRead(pid);
  if (!proj) throw new FlowError("No such project in this account (it may have been deleted).");
  return proj;
}

async function projectCreate(a) {
  const t = title(a.title);
  const p = await rpc(RPC.create, ["projects/*", [null, [t]], [null, 22]]);
  if (!isUuid(at(p, 0))) {
    throw new FlowError("Flow did not return the new project's id. Check flow_projects_list before creating again: " +
      "the project may exist.", { drift: true });
  }
  return { created: true, project_id: p[0], title: typeof at(p, 1, 0) === "string" ? p[1][0] : t, url: projectUrl(p[0]) };
}

async function projectRename(a) {
  const pid = projectId(a.project_id);
  const t = title(a.title);
  const p = await rpc(RPC.rename, [`projects/${pid}`, [t], [["project_title"]], [null, 22]], `/project/${pid}`);
  return { renamed: true, project_id: pid, title: typeof at(p, 0) === "string" ? p[0] : t, url: projectUrl(pid) };
}

// Permanent, so the caller must name the project it means: the id AND its current title. A model that mixed up two
// ids is stopped here instead of deleting the wrong project.
async function projectDelete(a) {
  const pid = projectId(a.project_id);
  const proj = await projectRead(pid);
  if (!proj) throw new FlowError("No such project in this account (it may already be deleted).");
  const said = String(a.confirm_title === undefined || a.confirm_title === null ? "" : a.confirm_title).trim();
  if (said !== proj.title.trim()) {
    throw new FlowError(`confirm_title does not match. This project is titled "${proj.title}". Deleting a project is ` +
      "permanent and removes everything in it: confirm with the owner, then pass that exact title as confirm_title.");
  }
  await rpc(RPC.remove, [`projects/${pid}`]);
  const still = await projectRead(pid).catch(() => undefined);
  return { deleted: still === null, project_id: pid, title: proj.title,
    ...(still === null ? {} : { note: "Flow accepted the delete but the project could not be confirmed gone; check flow_projects_list." }) };
}

// ---- media ---------------------------------------------------------------------------------------------------------
// A project read (Zzl0ze) holds two kinds of rows this server reads, both found by SHAPE rather than position:
//   generation record  [uuid, uuid, uuid, marker, null, DETAILS, ...]   8 slots for a video, 7 for an image
//       video: [workflow id, project id, media id, ...]; DETAILS[8] = [status] (6 submitted, 2 running, 3 done),
//       DETAILS[1] the prompt, DETAILS[0][0] created (seconds), DETAILS[13] size in bytes, DETAILS[10] the poster
//       image, slot 7 [0][8] the signed video URL and [0][12] the model key.
//   item row           [item id, _, _, [title, [time], archived, _, linked id, ...], project id]
//       the tile Flow's grid shows. `item id` is what Trash and Restore take; `archived` is true for a trashed item.
const STATUS = { 2: "running", 3: "done", 6: "submitted" };

function isRecord(n) {
  return isList(n) && n.length >= 6 && isList(n[5]) && isUuid(n[0]) && isUuid(n[1]) && isUuid(n[2]);
}

function isItemRow(n, pid) {
  return isList(n) && n.length >= 5 && isUuid(n[0]) && isList(n[3]) && typeof n[4] === "string" &&
    n[4].toLowerCase() === pid && n[0].toLowerCase() !== pid && !isUuid(n[1]);
}

function walk(node, visit, depth = 0) {
  if (!isList(node) || depth > 24) return;
  if (visit(node) === false) return;
  for (const c of node) walk(c, visit, depth + 1);
}

function clipUrl(v) {
  const u = httpsUrl(v);
  if (!u) return null;
  try {
    return new URL(u).pathname.startsWith("/asb/") ? null : u; // /asb/ is a thumbnail, not the clip
  } catch {
    return null;
  }
}

function decodeRecord(n) {
  const isVideo = n.length >= 8 && isList(n[7]);
  const cell = at(n, 5, 8);
  const code = isList(cell) && Number.isInteger(cell[0]) ? cell[0] : null;
  let status = isVideo ? (code === null ? "unknown" : STATUS[code] || "failed") : "done";
  const failure = isList(at(cell, 1)) && typeof cell[1][1] === "string" ? cell[1][1] : null;
  if (failure) status = "failed";
  const size = at(n, 5, 13);
  const model = at(n, 7, 0, 12);
  const prompt = at(n, 5, 1);
  return {
    node: n,
    ids: [n[0].toLowerCase(), n[2].toLowerCase()],
    workflow_id: n[0].toLowerCase(),
    media_id: n[2].toLowerCase(),
    kind: isVideo ? "video" : "image",
    status,
    status_code: code,
    failure,
    prompt: typeof prompt === "string" ? prompt : "",
    created_at: isoSeconds(at(n, 5, 0, 0)),
    size_bytes: Number.isInteger(size) ? size : null,
    model: typeof model === "string" ? model : null,
    video_url: isVideo ? clipUrl(at(n, 7, 0, 8)) : null,
  };
}

function parseContents(payload, pid) {
  const records = [];
  const rows = [];
  walk(payload, (n) => {
    if (isRecord(n)) {
      records.push(decodeRecord(n));
      return false;
    }
    if (isItemRow(n, pid)) {
      const meta = n[3];
      rows.push({
        id: n[0].toLowerCase(),
        title: typeof meta[0] === "string" ? meta[0] : "",
        trashed: meta[2] === true || meta[2] === 1,
        linked: isUuid(meta[4]) ? meta[4].toLowerCase() : null,
      });
      return false;
    }
    return true;
  });
  const byId = new Map();
  for (const r of records) for (const i of r.ids) if (!byId.has(i)) byId.set(i, r);
  const items = [];
  const used = new Set();
  for (const row of rows) {
    const rec = byId.get(row.id) || (row.linked && byId.get(row.linked)) || null;
    if (!rec) continue; // a row with no generation behind it (a collection, a scene) is not a media item
    used.add(rec);
    items.push({ id: row.id, other_id: row.linked, title: row.title, trashed: row.trashed, rec });
  }
  for (const rec of records) {
    if (used.has(rec)) continue;
    // No tile row matched: still list it, keyed the way Flow keys that kind (a video by its media id).
    items.push({ id: rec.kind === "video" ? rec.media_id : rec.workflow_id,
      other_id: rec.kind === "video" ? rec.workflow_id : rec.media_id, title: "", trashed: false, rec });
  }
  return items;
}

function publicItem(it) {
  const r = it.rec;
  const prompt = r.prompt.length > 300 ? r.prompt.slice(0, 300) + "..." : r.prompt;
  return {
    id: it.id,
    kind: r.kind,
    status: r.status,
    ...(r.failure ? { failure: r.failure } : {}),
    title: it.title || prompt.slice(0, 80),
    prompt,
    created_at: r.created_at,
    model: r.model,
    size_bytes: r.size_bytes,
    trashed: it.trashed,
  };
}

async function contents(pid) {
  let p;
  try {
    p = await rpc(RPC.contents, [`projects/${pid}`, null, null, null, [1]], `/project/${pid}`);
  } catch (e) {
    if (e.code === 5) throw new FlowError("No such project in this account (it may have been deleted).");
    throw e;
  }
  return parseContents(p, pid);
}

async function mediaList(a) {
  const pid = projectId(a.project_id);
  const kind = ["video", "image"].includes(a.kind) ? a.kind : "all";
  let items = await contents(pid);
  const total = items.length;
  items = items.filter((it) => (kind === "all" || it.rec.kind === kind) && (a.include_trashed === true || !it.trashed));
  items.sort((x, y) => String(y.rec.created_at || "").localeCompare(String(x.rec.created_at || "")));
  const limit = Math.min(Math.max(parseInt(a.limit, 10) || 50, 1), 200);
  return { project_id: pid, count: items.length, total_in_project: total, shown: Math.min(items.length, limit),
    media: items.slice(0, limit).map(publicItem) };
}

async function findItem(pid, id) {
  const items = await contents(pid);
  const it = items.find((x) => x.id === id || x.other_id === id || x.rec.ids.includes(id));
  if (!it) throw new FlowError("No media item with that id in this project. Take the id from flow_media_list.");
  return it;
}

// The freshest state of one generation. `as29s` is keyed by the workflow id; an image may not answer there, in which
// case the project read's own record stands.
async function fresh(pid, it) {
  if (it.rec.kind !== "video") return it.rec;
  try {
    const p = await rpc(RPC.media, [it.rec.workflow_id], `/project/${pid}`);
    let found = null;
    walk(p, (n) => {
      if (found) return false;
      if (isRecord(n)) {
        found = decodeRecord(n);
        return false;
      }
      return true;
    });
    return found || it.rec;
  } catch (e) {
    if (e.signedOut || e.lost) throw e;
    return it.rec;
  }
}

async function mediaGet(a) {
  const pid = projectId(a.project_id);
  const it = await findItem(pid, anyId(a.id));
  it.rec = await fresh(pid, it);
  return { project_id: pid, ...publicItem(it), downloadable: it.rec.status === "done" };
}

async function mediaWait(a) {
  const pid = projectId(a.project_id);
  const id = anyId(a.id);
  const budget = Math.min(Math.max(parseInt(a.timeout_s, 10) || 40, 5), 45) * 1000;
  const start = Date.now();
  const it = await findItem(pid, id);
  for (;;) {
    it.rec = await fresh(pid, it);
    if (it.rec.status === "done" || it.rec.status === "failed") break;
    if (Date.now() - start + 5000 > budget) break;
    await new Promise((r) => setTimeout(r, 5000)); // the Flow page polls on the same 5 second timer
  }
  const finished = it.rec.status === "done" || it.rec.status === "failed";
  return { project_id: pid, ...publicItem(it), finished,
    ...(finished ? {} : { note: "Still rendering. Call flow_media_wait again." }) };
}

// ---- download ------------------------------------------------------------------------------------------------------
// Signed URLs are fetched with NO cookie and only from Google's media hosts.
const MEDIA_HOSTS = [/^flow-content\.google$/, /(^|\.)googleusercontent\.com$/, /^storage\.googleapis\.com$/];
const MAX_BYTES = 2 * 1024 * 1024 * 1024;

function mediaHostOk(u) {
  const tb = testBase();
  if (tb && u.origin === tb) return true;
  return u.protocol === "https:" && MEDIA_HOSTS.some((re) => re.test(u.hostname));
}

function fileKind(buf) {
  const s = (a, b) => buf.slice(a, b).toString("latin1");
  if (buf.length >= 12 && s(4, 8) === "ftyp") return ["video", "mp4"];
  if (buf.length >= 3 && buf[0] === 0xff && buf[1] === 0xd8 && buf[2] === 0xff) return ["image", "jpg"];
  if (buf.length >= 8 && buf[0] === 0x89 && s(1, 4) === "PNG") return ["image", "png"];
  if (buf.length >= 12 && s(0, 4) === "RIFF" && s(8, 12) === "WEBP") return ["image", "webp"];
  if (buf.length >= 6 && /^GIF8[79]a$/.test(s(0, 6))) return ["image", "gif"];
  return null;
}

function candidateUrls(rec) {
  if (rec.kind === "video") return rec.video_url ? [rec.video_url] : [];
  const all = [...new Set(strings(rec.node).filter((s) => httpsUrl(s)))];
  const ok = all.filter((s) => {
    try {
      return mediaHostOk(new URL(s));
    } catch {
      return false;
    }
  });
  const full = ok.filter((s) => clipUrl(s));
  return full.length ? full : ok; // only a preview is listed: say so in the result
}

function safeName(s) {
  // eslint-disable-next-line no-control-regex
  return String(s || "").normalize("NFKC").replace(/[\u0000-\u001f\u007f<>:"/\\|?*]+/g, " ").replace(/\s+/g, " ")
    .trim().replace(/^\.+/, "").slice(0, 60).trim();
}

async function openMedia(url) {
  let u = new URL(url);
  for (let hop = 0; hop < 4; hop += 1) {
    if (!mediaHostOk(u)) throw new FlowError(`the file is on a host this server does not download from (${u.hostname})`);
    const res = await request(u, { headers: { "user-agent": USER_AGENT }, signal: AbortSignal.timeout(600000) }, "download");
    if (res.status >= 300 && res.status < 400 && res.headers.get("location")) {
      u = new URL(res.headers.get("location"), u);
      continue;
    }
    if (!res.ok || !res.body) throw new FlowError(`the download answered HTTP ${res.status} (the signed link may have expired; read the item again)`);
    return res;
  }
  throw new FlowError("too many redirects on the download");
}

let partSeq = 0;

async function mediaDownload(a) {
  const pid = projectId(a.project_id);
  const id = anyId(a.id);
  const dir = String(a.save_dir || process.env.GOOGLE_FLOW_DOWNLOAD_DIR || nodePath.join(os.homedir(), "google-flow")).trim();
  if (!nodePath.isAbsolute(dir)) throw new FlowError("save_dir must be an absolute folder path.");
  const it = await findItem(pid, id);
  it.rec = await fresh(pid, it);
  if (it.rec.status !== "done") {
    throw new FlowError(`This item is not finished (status: ${it.rec.status}). Wait with flow_media_wait first.`);
  }
  const urls = candidateUrls(it.rec);
  if (!urls.length) throw new FlowError("Flow listed no file for this item. Download it in the Flow page instead.");
  fs.mkdirSync(dir, { recursive: true });

  const res = await openMedia(urls[0]);
  partSeq += 1;
  const part = nodePath.join(dir, `.flow-${it.id.slice(0, 8)}-${process.pid}-${partSeq}.part`);
  const fd = fs.openSync(part, "w", 0o600);
  let size = 0;
  let head = Buffer.alloc(0);
  try {
    for await (const chunk of res.body) {
      const b = Buffer.from(chunk);
      if (head.length < 16) head = Buffer.concat([head, b]).slice(0, 16);
      size += b.length;
      if (size > MAX_BYTES) throw new FlowError("the file is larger than 2 GB");
      fs.writeSync(fd, b);
    }
  } catch (e) {
    fs.closeSync(fd);
    fs.rmSync(part, { force: true });
    throw e instanceof FlowError ? e : new FlowError(redact(`the download broke off: ${e && e.message ? e.message : e}`));
  }
  fs.closeSync(fd);
  const kind = fileKind(head);
  if (!kind) {
    fs.rmSync(part, { force: true });
    throw new FlowError("What Flow sent is not a video or an image, so nothing was saved.");
  }
  const stem = safeName(a.filename ? nodePath.basename(String(a.filename), nodePath.extname(String(a.filename))) : "") ||
    `${safeName(it.title || it.rec.prompt) || it.rec.kind}-${it.id.slice(0, 8)}`;
  let dest = nodePath.join(dir, `${stem}.${kind[1]}`);
  for (let i = 2; fs.existsSync(dest); i += 1) dest = nodePath.join(dir, `${stem}-${i}.${kind[1]}`);
  fs.renameSync(part, dest);
  const preview = it.rec.kind !== kind[0] || (it.rec.kind === "image" && !clipUrl(urls[0]));
  return { saved: true, path: dest, bytes: size, type: kind[1], id: it.id,
    ...(preview ? { note: "Flow only listed a preview for this item, so this file may be smaller than the original. " +
      "Use the download menu in the Flow page for the original." } : {}) };
}

// ---- trash ---------------------------------------------------------------------------------------------------------
async function archive(a, archived) {
  const pid = projectId(a.project_id);
  const it = await findItem(pid, anyId(a.id));
  if (it.trashed === archived) {
    return { project_id: pid, id: it.id, trashed: archived, note: archived ? "Already in Flow's Trash." : "Not in Flow's Trash." };
  }
  const send = async (id) => {
    const inner = archived
      ? [[[id, null, null, [null, null, 1], pid]], [["metadata.archived"]]]
      : [[[id, "", null, [], pid]], [["metadata.archived", "collection_id"]]];
    const p = await rpc(RPC.archive, inner, `/project/${pid}`);
    const flag = at(p, 0, 0, 3, 2);
    const now = flag === true || flag === 1;
    if (String(at(p, 0, 0, 0) || "").toLowerCase() !== id || now !== archived) {
      throw new FlowError("Flow answered, but its reply does not confirm the change. Check flow_media_list with " +
        "include_trashed before trying again.", { drift: true });
    }
  };
  try {
    await send(it.id);
  } catch (e) {
    // Flow keys a video by its media id and an image by its workflow id; a "not found" (code 5) on one means the
    // other. Trash and Restore undo each other, so the second try is safe.
    if (e.code !== 5 || !it.other_id || it.other_id === it.id) throw e;
    await send(it.other_id);
  }
  return { project_id: pid, id: it.id, kind: it.rec.kind, title: it.title, trashed: archived,
    note: archived ? "Moved to Flow's Trash. flow_media_restore brings it back." : "Restored from Flow's Trash." };
}

// ---- account -------------------------------------------------------------------------------------------------------
const GENERATE_NOTE = "This connection manages projects and media. It cannot start a generation, upload a file or " +
  "export 1080p: Flow accepts those only from its own page. To make a video or image, the prompt is submitted in the " +
  "Flow page of the project (the owner does it, or a signed-in browser session does), then flow_media_list, " +
  "flow_media_wait and flow_media_download pick the result up here.";

async function status() {
  const p = await rpc(RPC.credits, []);
  if (!isList(p)) throw new FlowError("Flow's credit reply is not in the expected shape.", { drift: true });
  const balance = Number.isInteger(p[0]) ? p[0] : 0; // Flow omits the slot at a zero balance
  return {
    signed_in: true,
    credits: balance,
    credits_refresh_at: isoSeconds(at(p, 6, 0)),
    flow_build: tokens && tokens.bl ? tokens.bl : null,
    note: GENERATE_NOTE,
  };
}

async function models() {
  const p = await rpc(RPC.models, []);
  const fam = at(p, 0, 4);
  const out = [];
  for (const f of isList(fam) ? fam : []) {
    if (!isList(f) || typeof f[0] !== "string") continue;
    out.push({
      name: f[0],
      key: typeof f[3] === "string" ? f[3] : null,
      alias: typeof f[4] === "string" ? f[4] : null,
      enabled: f[2] === true || f[2] === 1,
      retires_on: typeof f[6] === "string" ? f[6] : isList(f[6]) ? f[6].filter(Number.isInteger).join("-") || null : null,
    });
  }
  if (!out.length) throw new FlowError("Flow's model catalog is not in the expected shape. Its wire format may have changed.", { drift: true });
  return { count: out.length, models: out };
}

// ---- tools ---------------------------------------------------------------------------------------------------------
const S = (properties, required) => ({ type: "object", properties: properties || {}, required: required || [], additionalProperties: false });
const RO = { readOnlyHint: true, destructiveHint: false, openWorldHint: true };
const RW = { readOnlyHint: false, destructiveHint: false, openWorldHint: true };
const PID = { type: "string", description: "Project id (UUID): the last part of the project's address, or from flow_projects_list" };
const MID = { type: "string", description: "Media item id from flow_media_list" };

const TOOLS = [
  {
    name: "flow_status",
    description: "Check the Google Flow sign-in of this connection and read the account's credit balance. Call it " +
      "first, and whenever another Flow tool reports an expired sign-in. Free: reads only.",
    inputSchema: S(),
    annotations: RO,
    run: status,
  },
  {
    name: "flow_models",
    description: "List the video and image models Google Flow offers this account, with any retirement date. Free.",
    inputSchema: S(),
    annotations: RO,
    run: models,
  },
  {
    name: "flow_projects_list",
    description: "List the account's Google Flow projects (the 21 most recently changed): id, title, address.",
    inputSchema: S(),
    annotations: RO,
    run: projectsList,
  },
  {
    name: "flow_project_get",
    description: "Read one Google Flow project's title and address by id.",
    inputSchema: S({ project_id: PID }, ["project_id"]),
    annotations: RO,
    run: projectGet,
  },
  {
    name: "flow_media_list",
    description: "List the videos and images in a Google Flow project, newest first: id, kind, status (submitted, " +
      "running, done, failed), prompt, model, size. Use it to find what a generation produced.",
    inputSchema: S({
      project_id: PID,
      kind: { type: "string", enum: ["all", "video", "image"] },
      include_trashed: { type: "boolean", description: "Also list items in Flow's Trash (default false)" },
      limit: { type: "integer", minimum: 1, maximum: 200, description: "Default 50" },
    }, ["project_id"]),
    annotations: RO,
    run: mediaList,
  },
  {
    name: "flow_media_get",
    description: "Read the current state of one video or image in a Google Flow project.",
    inputSchema: S({ project_id: PID, id: MID }, ["project_id", "id"]),
    annotations: RO,
    run: mediaGet,
  },
  {
    name: "flow_media_wait",
    description: "Wait for a video that is still rendering in Google Flow. Answers within about 45 seconds: when " +
      "`finished` is false, call it again. Free: it only reads the state.",
    inputSchema: S({ project_id: PID, id: MID, timeout_s: { type: "integer", minimum: 5, maximum: 45 } }, ["project_id", "id"]),
    annotations: RO,
    run: mediaWait,
  },
  {
    name: "flow_project_create",
    description: "Create a new, empty Google Flow project with the given title. Costs no credits.",
    inputSchema: S({ title: { type: "string", minLength: 1, maxLength: 120 } }, ["title"]),
    annotations: RW,
    run: projectCreate,
  },
  {
    name: "flow_project_rename",
    description: "Change the title of a Google Flow project.",
    inputSchema: S({ project_id: PID, title: { type: "string", minLength: 1, maxLength: 120 } }, ["project_id", "title"]),
    annotations: RW,
    run: projectRename,
  },
  {
    name: "flow_media_download",
    description: "Save a finished video or image from a Google Flow project to a file on the machine running Javis. " +
      "Costs no credits and never regenerates. save_dir is an absolute folder (for example a folder inside the " +
      "brain); the file name comes from the item's title unless filename is given. Returns the saved path.",
    inputSchema: S({
      project_id: PID,
      id: MID,
      save_dir: { type: "string", description: "Absolute folder to save into" },
      filename: { type: "string", description: "File name without extension (optional)" },
    }, ["project_id", "id"]),
    annotations: RW,
    run: mediaDownload,
  },
  {
    name: "flow_media_restore",
    description: "Bring a video or image back from Flow's Trash into its project.",
    inputSchema: S({ project_id: PID, id: MID }, ["project_id", "id"]),
    annotations: RW,
    run: (a) => archive(a, false),
  },
  {
    name: "flow_media_trash",
    description: "Move a video or image of a Google Flow project to Flow's Trash. It leaves the project's grid; " +
      "flow_media_restore brings it back.",
    inputSchema: S({ project_id: PID, id: MID }, ["project_id", "id"]),
    annotations: { readOnlyHint: false, destructiveHint: true, openWorldHint: true },
    run: (a) => archive(a, true),
  },
  {
    name: "flow_project_delete",
    description: "PERMANENTLY delete a Google Flow project and everything in it. Cannot be undone. Requires the " +
      "project's exact current title as confirm_title, after the owner confirmed which project to delete.",
    inputSchema: S({
      project_id: PID,
      confirm_title: { type: "string", description: "The project's exact current title" },
    }, ["project_id", "confirm_title"]),
    annotations: { readOnlyHint: false, destructiveHint: true, openWorldHint: true },
    run: projectDelete,
  },
];

// ---- MCP over stdio ------------------------------------------------------------------------------------------------
function send(msg) {
  process.stdout.write(JSON.stringify(msg) + "\n");
}

function out(data) {
  let t = redact(JSON.stringify(data));
  if (t.length > MAX_OUT) t = t.slice(0, MAX_OUT) + `\n... (cut, ${t.length - MAX_OUT} more characters; narrow the request)`;
  return t;
}

async function handle(m) {
  const { id: rid, method, params } = m;
  if (method === "initialize") {
    return {
      protocolVersion: (params && params.protocolVersion) || "2025-06-18",
      capabilities: { tools: {} },
      serverInfo: { name: "javis-google-flow", version: VERSION },
    };
  }
  if (method === "ping") return {};
  if (method === "tools/list") {
    return { tools: TOOLS.map(({ name, description, inputSchema, annotations }) => ({ name, description, inputSchema, annotations })) };
  }
  if (method === "tools/call") {
    const t = TOOLS.find((x) => x.name === (params && params.name));
    if (!t) throw Object.assign(new Error(`no tool named ${params && params.name}`), { code: -32602 });
    try {
      const data = await t.run((params && params.arguments) || {});
      return { content: [{ type: "text", text: out(data) }] };
    } catch (e) {
      let msg = redact(e && e.message ? e.message : e);
      if (e && e.lost && t.annotations.readOnlyHint === false) {
        msg += " The outcome is unknown: read the current state before trying again, so nothing is done twice.";
      }
      return { content: [{ type: "text", text: "Error: " + msg }], isError: true };
    }
  }
  if (rid === undefined) return undefined; // notifications need no answer
  throw Object.assign(new Error(`method not supported: ${method}`), { code: -32601 });
}

if (require.main === module) {
  let buf = "";
  let pending = 0;
  let closed = false;
  const maybeExit = () => { if (closed && pending === 0) process.exit(0); };
  process.stdin.setEncoding("utf8");
  process.stdin.on("data", (chunk) => {
    buf += chunk;
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (!line) continue;
      let m;
      try {
        m = JSON.parse(line);
      } catch {
        send({ jsonrpc: "2.0", id: null, error: { code: -32700, message: "parse error" } });
        continue;
      }
      pending += 1;
      handle(m).then(
        (result) => { if (m.id !== undefined && result !== undefined) send({ jsonrpc: "2.0", id: m.id, result }); },
        (e) => { if (m.id !== undefined) send({ jsonrpc: "2.0", id: m.id, error: { code: e.code || -32603, message: redact(e.message) } }); },
      ).finally(() => { pending -= 1; maybeExit(); });
    }
  });
  // The client closed stdin: answer the calls still in flight, then exit.
  process.stdin.on("end", () => { closed = true; maybeExit(); });
  process.stderr.write(`javis-google-flow ${VERSION}\n`);
}

module.exports = { parseCookies, parseContents, frames, fileKind, redact };

// Runs the real eon package in Pyodide, inside a Web Worker (sync XHR is only allowed in workers).
import { loadPyodide } from "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs";

const DB_NAME = "eon-demo", STORE = "kv", KEY = "eon.db";
function idb() {
  return new Promise((res, rej) => {
    const r = indexedDB.open(DB_NAME, 1);
    r.onupgradeneeded = () => r.result.createObjectStore(STORE);
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
}
async function idbGet() {
  const db = await idb();
  return new Promise((res, rej) => { const q = db.transaction(STORE).objectStore(STORE).get(KEY); q.onsuccess = () => res(q.result); q.onerror = () => rej(q.error); });
}
async function idbPut(bytes) {
  const db = await idb();
  return new Promise((res, rej) => { const t = db.transaction(STORE, "readwrite"); t.objectStore(STORE).put(bytes, KEY); t.oncomplete = res; t.onerror = () => rej(t.error); });
}
async function idbClear() {
  const db = await idb();
  return new Promise((res, rej) => { const t = db.transaction(STORE, "readwrite"); t.objectStore(STORE).delete(KEY); t.oncomplete = res; t.onerror = () => rej(t.error); });
}

const PY_HELPER = `
import io, json, contextlib, sys
sys.path.insert(0, "/app")
from js import XMLHttpRequest
from eon import cli

def fetcher(url, timeout=15):
    if "wikipedia.org" in url and "origin=" not in url:
        url += "&origin=*"
    try:
        x = XMLHttpRequest.new()
        x.open("GET", url, False)
        x.send()
    except Exception as e:
        raise OSError("network request failed (blocked or offline)") from e
    if x.status != 200:
        raise OSError("HTTP " + str(x.status))
    return x.responseText.encode("utf-8")

def run(argv_json):
    argv = json.loads(argv_json)
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(["--state", "/state"] + argv, fetcher=fetcher)
    return json.dumps({"code": code, "out": out.getvalue(), "err": err.getvalue()})
`;

let py = null;
const ready = (async () => {
  py = await loadPyodide();
  const bundle = await (await fetch("eon_bundle.json")).json();
  py.FS.mkdirTree("/app/eon");
  py.FS.mkdirTree("/state");
  for (const [name, src] of Object.entries(bundle)) py.FS.writeFile("/app/eon/" + name, src);
  const saved = await idbGet();
  const restored = !!saved;
  if (saved) py.FS.writeFile("/state/eon.db", saved);
  py.runPython(PY_HELPER);
  return { restored, python: py.runPython("import sys; sys.version.split()[0]") };
})();

onmessage = async (e) => {
  const { id, cmd, argv } = e.data;
  try {
    const info = await ready;
    if (cmd === "init") { postMessage({ id, ok: true, info }); return; }
    if (cmd === "reset") {
      try { py.FS.unlink("/state/eon.db"); } catch (_) {}
      await idbClear();
      postMessage({ id, ok: true }); return;
    }
    const res = JSON.parse(py.globals.get("run")(JSON.stringify(argv)));
    try { await idbPut(py.FS.readFile("/state/eon.db")); } catch (_) {}
    postMessage({ id, ok: true, res });
  } catch (err) {
    postMessage({ id, ok: false, error: String(err) });
  }
};

"use strict";
/* ===================================================================== other machines: remotes, this server, connect */
/* Other machines: servers this one reaches (`orbit remote add`, or Add a machine…). The server shows their sessions as
   its own (in your groups, tagged with their machine; ids NAME~ID; NAME/session for orbit-agent); "Open its page" opens that machine's own
   page in the browser, signed in with its token. */
const REMOTES_TAB = { name: "Other machines", empty: "No other machines. On one: orbit serve --remote, then orbit url; here: Add a machine…", items: async () => {
  const rows = (await api("GET", "/api/remotes")).remotes;
  const out = [];
  for (const r of rows) {
    const rm = where => menu([{ label: "Open its page", run: () => openRemote(r.name) },
      { label: `Remove ${r.name}…`, danger: true, run: () => removeRemote(r.name) }], where);
    out.push({ label: r.name, icon: "external", detail: r.url, tag: r.ok ? `${r.sessions.length} session${r.sessions.length === 1 ? "" : "s"}` : "unreachable",
               key: r.ok ? "" : (r.error || "").slice(0, 60), match: `${r.name} ${r.url}`, run: () => openRemote(r.name), menu: rm });
    for (const s of r.sessions)
      out.push({ label: `${r.name}/${s.name}`, icon: "terminal", detail: `${s.cwd} · ${harnessLabel(s.harness || "claude")}`, tag: s.state,
                 match: `${r.name} ${s.name} ${s.cwd}`, run: () => S.sessions.has(`${r.name}~${s.id}`) ? switchTo(`${r.name}~${s.id}`) : openRemote(r.name, s.id), menu: rm });
  }
  out.push({ label: "Add a machine…", icon: "plus", detail: "a URL from `orbit url` on it", match: "add machine remote", run: addRemote });
  return out;
} };
function remotesDialog() { finder({ title: "Other machines", tabs: [REMOTES_TAB] }); }
async function openRemote(name, session = "") {
  try { await api("POST", `/api/remotes/${name}/open`, { session }); } catch (e) { toast(e.message); }
}
async function addRemote() {
  const v = await dialog({ title: "Add a machine", ok: "Add", fields: [
      { key: "url", label: "URL (on that machine: orbit url)", placeholder: "http://100.x.y.z:8770/?token=…" },
      { key: "name", label: "Name (its sessions become name/session; empty: the URL's host)", placeholder: "gpu-box" }],
    validate: v => !/[?&]token=/.test(v.url) ? "The URL needs its ?token= (orbit url prints it)." :
                   v.name.trim() && !/^[a-z0-9][a-z0-9_-]{0,31}$/.test(v.name.trim().toLowerCase()) ? "A name: lower-case letters, digits, - and _." : null });
  if (!v) return;
  try { const r = await api("POST", "/api/remotes", { name: v.name, url: v.url.trim() }); toast(`Added ${r.name}: its sessions are ${r.name}/… for orbit-agent`); remotesDialog(); }
  catch (e) { toast(e.message); }
}
async function removeRemote(name) {
  if (!(await confirmDialog({ title: `Remove ${name}?`, body: "Its sessions keep running there; this machine just stops reaching it.", ok: "Remove" }))) return;
  try { await api("POST", `/api/remotes/${name}/delete`, {}); toast(`Removed ${name}`); } catch (e) { toast(e.message); }
}
/* Settings → Machines: whether other machines may reach this server, and the servers this one reaches (their
   sessions show here, in your groups, tagged with their machine). Both act at once: they are the server's, not this device's. */
/* A QR code of text, as SVG (vendor/qrcode.js). */
function qrSvg(text) {
  const q = qrcode(0, "M"); q.addData(text); q.make();
  return q.createSvgTag({ cellSize: 4, margin: 2, scalable: true });
}
function servedHere() { return ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname); }  // (this page is on its server's machine)
function machinesPane(pane, keys) {
  // This server's own sharing (HTTPS, plain HTTP, its token and codes) is set on its machine; the machines it reaches
  // (Other machines, below) from any screen of it: a tablet or the phone adds one as the Mac does.
  if (!servedHere())
    setRow(pane, "This server", `${esc(location.host)}: its HTTPS and sharing are set on that machine. The machines it reaches are below.`)
      .insertAdjacentHTML("beforeend", canChangeServer() ? `<button type="button" class="btn sm" data-chserver>Change server…</button>` : "");
  else thisServerSection(pane);
  otherMachinesSection(pane, keys);
}
function thisServerSection(pane) {
  setHeading(pane, "This server");
  // HTTPS by Tailscale: what other machines and the phone use (a phone's browser asks HTTPS for its app, the
  // microphone, notifications). This Mac's own window stays on http://127.0.0.1, so it works with Tailscale down.
  const httpsCtl = setRow(pane, "HTTPS for other machines and your phone", "By Tailscale, at this Mac's Tailscale name, with a real certificate. This window stays on 127.0.0.1.");
  const httpsBox = document.createElement("div"); httpsBox.className = "set-block"; pane.appendChild(httpsBox);
  let hsw = null, qrOpen = "", lastHttps = null;  // (qrOpen: "phone" | "ipad" | "join", the code shown)
  const drawHttps = st => {
    lastHttps = st;
    if (!hsw) hsw = toggleSwitch(httpsCtl, { on: st.on, label: "HTTPS for other machines and your phone",
      onChange: async on => {
        httpsBox.innerHTML = `<div class="set-line"><span class="set-desc">${on ? "Asking Tailscale for a certificate…" : "Turning it off…"}</span></div>`;
        drawHttps(await api("POST", "/api/https", { on }));
        api("GET", "/api/sharing").then(drawShare).catch(() => {});  // (HTTPS on turns plain HTTP off)
      } });
    hsw.set(st.on); hsw.el.disabled = !st.available;
    if (!st.on) {
      qrOpen = "";
      httpsBox.innerHTML = `<div class="set-line"><span class="set-desc">${st.error ? esc(st.error)
        : `Off. Turning it on serves https://${esc(st.host || "this-mac.tailnet.ts.net")}:${st.port || 8443}.`}</span></div>`;
      return;
    }
    httpsBox.innerHTML = `<div class="set-line"><code class="murl">${esc(st.open_url.replace(/token=.*/, "token=…"))}</code>
        <button type="button" class="btn sm" data-copyurl="${esc(st.open_url)}">Copy URL</button>
        <button type="button" class="btn sm${qrOpen === "phone" ? " on" : ""}" data-qr="phone" aria-expanded="${qrOpen === "phone"}" title="The phone's app: an iPhone or an Android phone">Phone…</button>
        <button type="button" class="btn sm${qrOpen === "ipad" ? " on" : ""}" data-qr="ipad" aria-expanded="${qrOpen === "ipad"}" title="The whole of Orbit, made for touch: an iPad or an Android tablet">Tablet…</button>
        <button type="button" class="btn sm${qrOpen === "android" ? " on" : ""}" data-qr="android" aria-expanded="${qrOpen === "android"}" title="The Android app (a tablet or a phone): voice calls go on with the screen off">Android app…</button>
        <button type="button" class="btn sm${qrOpen === "mac" ? " on" : ""}" data-qr="mac" aria-expanded="${qrOpen === "mac"}" title="The Mac app on another Mac, showing this server (no server there)">Mac app…</button>
        <button type="button" class="btn sm${qrOpen === "join" ? " on" : ""}" data-qr="join" aria-expanded="${qrOpen === "join"}" title="A code another Orbit's phone scans to add this machine">Add to another Orbit…</button></div>
      <div class="set-line"><span class="set-desc">On the other machine: Settings → Machines → Add, with this URL.</span></div>
      ${qrOpen === "join" ? `<div class="mqr"><div class="qr">${qrSvg(st.join_url)}</div><ol class="set-desc">
        <li>On the phone of the Orbit that should reach this machine: Settings → Add a machine → Scan.</li>
        <li>It is added as <b>${esc(new URL(st.join_url).searchParams.get("name") || "")}</b> (a name you can change there).</li>
        <li>The code carries this machine's token: show it only to your own devices.</li></ol></div>`
      : qrOpen === "mac" ? (st.mac_built ? `<div class="set-line"><code class="murl">${esc(st.mac_cmd.replace(/token=[^']*/, "token=…"))}</code>
        <button type="button" class="btn sm" data-copyurl="${esc(st.mac_cmd)}">Copy command</button></div><ol class="set-desc">
        <li>On the other Mac (Apple silicon, Tailscale on, in this tailnet): paste it into Terminal.</li>
        <li>It downloads this Mac's build of the app into ~/Applications and opens it, showing this server: no server runs there.
          Run it again for a newer build. (Connect to Server… in the app's menu changes the server it shows.)</li>
        <li>The command carries this machine's token: give it only to your own Macs.</li></ol>`
        : `<div class="set-line"><span class="set-desc">No Mac app built here: run <code>app/build-app.sh</code> on this Mac, then open this again.</span></div>`)
      : qrOpen === "android" ? (st.android_built ? `<div class="mqr"><div class="qr">${qrSvg(st.android_url)}</div><ol class="set-desc">
        <li>Scan this with the Android device's camera (Tailscale on, in this tailnet); open it in Chrome: Orbit.apk downloads.</li>
        <li>Open it; allow Chrome to install apps when asked; Install. Later builds install over it, the pairing kept.</li>
        <li>Open Orbit → Scan the code: <b>Tablet…</b> here (or <b>Phone…</b>). Voice calls go on with the screen off (a notification: End, Mute).</li></ol></div>`
        : `<div class="set-line"><span class="set-desc">Not built yet: run <code>android/install.sh</code> on this Mac (it installs what it needs, then builds the app into dist/Orbit.apk), then open this again.</span></div>`)
      : qrOpen ? `<div class="mqr"><div class="qr">${qrSvg(qrOpen === "ipad" ? st.ipad_url : st.phone_url)}</div><ol class="set-desc">
        <li>Scan this with the ${qrOpen === "ipad" ? "tablet" : "phone"}'s camera (it needs Tailscale on, in this tailnet); open it in Safari on an
          ${qrOpen === "ipad" ? "iPad" : "iPhone"}, in Chrome on Android.</li>
        <li>Safari: Share → Add to Home Screen. Chrome: ⋮ → Add to home screen → Install.</li>
        <li>Orbit opens from its icon, logged in, full screen${qrOpen === "ipad" ? ": the whole of Orbit, made for touch (and a keyboard, if one is attached)" : ""}.</li></ol></div>` : ""}`;
  };
  httpsBox.addEventListener("click", e => {
    const t = e.target.closest("button"); if (!t) return;
    if (t.dataset.copyurl) return copyText(t.dataset.copyurl);
    if ("qr" in t.dataset) { qrOpen = qrOpen === t.dataset.qr ? "" : t.dataset.qr; drawHttps(lastHttps); }
  });
  const shareCtl = setRow(pane, "Plain HTTP on the network", "Without HTTPS (a machine with no Tailscale certificate): it listens on this Mac's Tailscale address, else the LAN's. With HTTPS on, it is not needed.");
  const urlBox = document.createElement("div"); urlBox.className = "set-block"; pane.appendChild(urlBox);
  let sw = null;
  const drawShare = st => {
    if (!sw) sw = toggleSwitch(shareCtl, { on: st.on, label: "Plain HTTP on the network",
      onChange: async on => drawShare(await api("POST", "/api/sharing", { on })) });
    sw.set(st.on);
    urlBox.innerHTML = st.on ? st.urls.map(u => `<div class="set-line"><code class="murl">${esc(u.replace(/token=.*/, "token=…"))}</code>
        <button type="button" class="btn sm" data-copyurl="${esc(u)}">Copy URL</button></div>`).join("") +
      `<div class="set-line"><span class="set-desc">Listening on ${esc(st.addresses.join(", "))}:${st.port}. On the other machine: Settings → Machines → Add.</span>
        <button type="button" class="btn sm" data-rotate>New token…</button></div>`
      : `<div class="set-line"><span class="set-desc">${st.available.length ? `Off. Turning it on listens on ${esc(st.available.join(", "))}:${st.port}.` : "Off. This Mac has no network address."}</span></div>`;
  };
  urlBox.addEventListener("click", async e => {
    const t = e.target.closest("button"); if (!t) return;
    if (t.dataset.copyurl) return copyText(t.dataset.copyurl);
    if ("rotate" in t.dataset && confirm("A new token: every machine that reaches this one must add it again with the new URL.")) {
      try { drawShare(await api("POST", "/api/sharing/rotate", {})); toast("New token: copy the URL again"); } catch (err) { toast(err.message); }
    }
  });
  // The home network: plain HTTP on this Mac's private LAN address too, for a device that cannot join Tailscale (an
  // Orbit voice device, devices/voice-s3); whatever HTTPS and the switch above are. Its token is readable to anyone
  // watching that network's traffic: a home network only.
  const lanCtl = setRow(pane, "Home network (a device without Tailscale)", "Plain HTTP on this Mac's home-network address too, for an Orbit voice device. The token crosses that network unencrypted: switch it on at home only.");
  const lanBox = document.createElement("div"); lanBox.className = "set-block"; pane.appendChild(lanBox);
  let lsw = null;
  const drawLan = st => {
    if (!st) return;
    if (!lsw) lsw = toggleSwitch(lanCtl, { on: st.on, label: "Home network",
      onChange: async on => { try { drawLan(await api("POST", "/api/sharing/lan", { on })); } catch (e) { toast(e.message); lsw.set(false); } } });
    lsw.set(st.on);
    lanBox.innerHTML = `<div class="set-line"><span class="set-desc">${st.on ? `On: ${esc(st.addresses.map(a => `http://${a}:${st.port}`).join(", "))} (the device's Orbit address)`
      : st.available.length ? `Off. Turning it on listens on ${esc(st.available.join(", "))}:${st.port}.` : "Off. This Mac is on no private home network now."}</span></div>`;
  };
  api("GET", "/api/sharing?fresh=1").then(st => { drawHttps(st.https); drawShare(st); drawLan(st.lan); }).catch(e => { urlBox.innerHTML = `<div class="set-line"><span class="set-desc">${esc(e.message)}</span></div>`; });
}
/* A camera here (a tablet, a phone, a Mac with one; HTTPS or this machine: getUserMedia needs a secure page). */
const canScan = () => !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.isSecureContext);
function otherMachinesSection(pane, keys) {
  setHeading(pane, "Other machines");
  const list = document.createElement("div"); list.className = "set-block"; pane.appendChild(list);
  const form = document.createElement("div"); form.className = "set-block madd";
  form.innerHTML = (canScan() && matchMedia("(pointer: coarse)").matches ? `<div class="set-line"><button type="button" class="btn" data-scan>${I("scan", 14)} Scan its code</button>
      <span class="set-desc">On that machine: Settings → Machines → Add to another Orbit…</span></div>
      <div class="scanbox" hidden><video playsinline muted autoplay></video><span class="scanframe"></span></div>` : "") +
      `<div class="set-line"><input class="fin" data-k="url" placeholder="https://gpu-box.tailnet.ts.net:8443/?token=…" title="Copy URL on that machine (Settings → Machines), or run orbit url there" spellcheck="false" autocomplete="off" autocapitalize="off"></div>
      <div class="set-line"><input class="fin" data-k="name" placeholder="name" spellcheck="false" autocomplete="off" autocapitalize="off">
      <span class="set-desc mhint">its sessions show as <b>name</b>/…</span>
      <button type="button" class="btn primary" data-addremote disabled>Add</button></div><div class="set-desc merr"></div>`;
  pane.appendChild(form);
  const drawList = rows => {
    // "connecting": its first answer is still on the way (just added, or the server just started): not an error
    const st = r => r.enabled === false ? "" : r.ok ? "ready" : r.error === "connecting" ? "starting" : "notready";
    const how = r => r.enabled === false ? "off: kept, not reached" : r.ok ? `${r.sessions.length} session${r.sessions.length === 1 ? "" : "s"}` : r.error === "connecting" ? "connecting…" : esc(r.error || "unreachable");
    list.innerHTML = rows.map(r => `<div class="set-row machine${r.enabled === false ? " moff" : ""}" data-remote="${esc(r.name)}"><div class="set-text">
        <div class="set-label"><span class="dot ${st(r)}"></span>${esc(r.label || r.name)}</div>
        <div class="set-desc">${esc(r.url)} · ${how(r)} · <span class="mono" title="Its sessions are ${esc(r.name)}/… for orbit-agent">${esc(r.name)}</span></div></div>
        <div class="set-ctl"><span class="mtoggle"></span><button type="button" class="btn sm" data-renremote>Rename</button><button type="button" class="btn sm" data-rmremote="${esc(r.name)}">Remove</button></div></div>`).join("")
      || `<div class="set-line"><span class="set-desc">None yet. Each shows in the left panel as a section of its own, its groups as they are there.</span></div>`;
    for (const r of rows) {  // on / off: off keeps it here (its address, its token), unreached, its sessions and groups not shown
      const row = list.querySelector(`[data-remote="${CSS.escape(r.name)}"] .mtoggle`);
      if (row) toggleSwitch(row, { on: r.enabled !== false, label: `Reach ${r.label || r.name}`,
        onChange: async on => { await api("POST", `/api/remotes/${r.name}/update`, { enabled: on }); loadList(); } });
    }
  };
  // The list follows the machines while it is shown: every 2 s while one is connecting or unreachable.
  let again = null;
  const loadList = () => api("GET", "/api/remotes").then(d => {
    if (!list.isConnected || renaming) return;
    known = d.remotes; drawList(d.remotes); refresh();
    clearTimeout(again);
    if (d.remotes.some(r => !r.ok)) again = setTimeout(() => { if (list.isConnected) loadList(); }, 2000);
  }).catch(() => { if (list.isConnected) drawList([]); });
  loadList();
  /* Rename: the name becomes a field where it is (Settings stays open); ⏎ or leaving it keeps it, Esc puts it back. */
  let renaming = null;  // {inp, key, was}
  const renameDone = async keep => {
    const r = renaming; if (!r) return;
    renaming = null;
    const v = r.inp.value.trim();
    if (keep && v && v !== r.was) {
      try { await api("POST", `/api/remotes/${r.key}/update`, { label: v }); } catch (err) { toast(err.message); }
    }
    loadList();
  };
  const renameInPlace = row => {
    const key = row.dataset.remote, cur = known.find(x => x.name === key) || {}, lab = row.querySelector(".set-label");
    const was = cur.label || key;
    lab.innerHTML = `<input class="fin mren" value="${esc(was)}" maxlength="60" spellcheck="false" autocomplete="off" aria-label="The machine's name">`;
    const inp = lab.querySelector("input");
    renaming = { inp, key, was };
    clearTimeout(again);  // (no redraw while it is typed)
    inp.addEventListener("blur", () => renameDone(true));
    inp.focus(); inp.select();
  };
  keys.push({ isOpen: () => !!renaming && document.activeElement === renaming.inp,
    onKey: (e, combo) => { if (combo === "Enter") { renameDone(true); return true; } if (combo === "Escape") { renameDone(false); return true; } return false; } });
  list.addEventListener("click", async e => {
    const rn = e.target.closest("[data-renremote]");
    if (rn) { renameInPlace(rn.closest("[data-remote]")); return; }
    const t = e.target.closest("[data-rmremote]"); if (!t) return;
    try { await api("POST", `/api/remotes/${t.dataset.rmremote}/delete`, {}); loadList(); } catch (err) { toast(err.message); }
  });
  // The name follows the URL's host (http://build-box:8770 → build-box) until you type one: any name (letters of any
  // case, spaces, any script); its key (its sessions' NAME/…, its paths) is made from it (remote.slug).
  const urlIn = form.querySelector('[data-k="url"]'), nameIn = form.querySelector('[data-k="name"]');
  const err = form.querySelector(".merr"), hint = form.querySelector(".mhint"), addBtn = form.querySelector("[data-addremote]");
  let named = false;
  const slugOf = n => n.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9_]+/g, "-").replace(/^[-_]+|[-_]+$/g, "").slice(0, 32).replace(/[-_]+$/, "");  // (remote.slug)
  const fromUrl = u => { try { const h = new URL(u).hostname; return /^[\d.]+$|:/.test(h) ? "" : h.split(".")[0].toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 32); } catch { return ""; } };
  const offered = u => { try { return (new URL(u).searchParams.get("name") || "").trim().slice(0, 60); } catch { return ""; } };  // (remote.join_url)
  const problem = () => {
    const url = urlIn.value.trim(), name = nameIn.value.trim();
    if (!url) return "";
    if (!/^https?:\/\/[^/?#\s]+/.test(url)) return "A URL like https://gpu-box.tailnet.ts.net:8443/?token=…";
    if (!/[?&]token=[^&\s]+/.test(url)) return "The URL needs its ?token= (Copy URL on that machine: it has it).";
    if (!name) return "A name: the URL is an address, so give the machine a name.";
    if (!slugOf(name) && !fromUrl(url)) return "A name with a letter or a digit in it (or a URL with a host name).";
    if (machineNames().some(m => (m.label || m.name).toLowerCase() === name.toLowerCase())) return `There is a machine called ${name} already.`;
    return "";
  };
  const refresh = () => {
    if (!named) nameIn.value = offered(urlIn.value.trim()) || fromUrl(urlIn.value.trim());  // (its own name, when its code offers one)
    const p = problem();
    err.textContent = p; addBtn.disabled = !!p || !urlIn.value.trim();
    hint.innerHTML = `orbit-agent: <b>${esc(slugOf(nameIn.value.trim()) || fromUrl(urlIn.value.trim()) || "name")}</b>/…`;
  };
  let known = [];
  const machineNames = () => known;
  urlIn.addEventListener("input", refresh);
  nameIn.addEventListener("input", () => { named = !!nameIn.value.trim(); refresh(); });
  const add = async () => {
    refresh();
    const url = urlIn.value.trim(), name = nameIn.value.trim();
    if (err.textContent || !url) return;
    err.textContent = "Connecting…";
    try {
      const r = await api("POST", "/api/remotes", { name, url });
      err.textContent = ""; form.querySelectorAll("input").forEach(i => { i.value = ""; }); named = false; refresh();
      toast(`Added ${r.label || r.name}: a section of its own in the left panel`); loadList();
    } catch (e2) { err.textContent = e2.message; }
  };
  form.addEventListener("click", e => { if (e.target.closest("[data-addremote]")) add(); if (e.target.closest("[data-scan]")) scan(); });
  /* Scan its code (the phone's Add a machine, the same): the camera, jsQR on each frame, the URL filled in. */
  let cam = null;
  const box = form.querySelector(".scanbox");
  const stopCam = () => { if (cam) { cam.getTracks().forEach(t => t.stop()); cam = null; } if (box) box.hidden = true; };
  new MutationObserver((_, o) => { if (!form.isConnected) { stopCam(); o.disconnect(); } }).observe(document.body, { childList: true, subtree: true });  // (Settings closed: the camera off)
  const scan = async () => {
    if (cam) { stopCam(); return; }
    try {
      if (!window.jsQR) await new Promise((ok, no) => { const s = document.createElement("script"); s.src = "/vendor/jsQR.js"; s.onload = ok; s.onerror = () => no(new Error("The scanner did not load")); document.head.appendChild(s); });
      cam = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
    } catch (e) { err.textContent = e && e.name === "NotAllowedError" ? "The camera was refused: allow it for this site, or paste the URL." : (e && e.message) || "No camera"; return; }
    const v = box.querySelector("video"), cv = document.createElement("canvas"), cx = cv.getContext("2d", { willReadFrequently: true });
    box.hidden = false; err.textContent = ""; v.srcObject = cam; v.play().catch(() => {});
    const look = () => {
      if (!cam) return;
      if (v.readyState >= 2 && v.videoWidth) {
        const k = Math.min(1, 640 / v.videoWidth);
        cv.width = Math.round(v.videoWidth * k); cv.height = Math.round(v.videoHeight * k);
        cx.drawImage(v, 0, 0, cv.width, cv.height);
        const hit = jsQR(cx.getImageData(0, 0, cv.width, cv.height).data, cv.width, cv.height, { inversionAttempts: "dontInvert" });
        if (hit && /^https?:\/\/.+[?&]token=/.test(hit.data)) { stopCam(); urlIn.value = hit.data; named = false; refresh(); if (navigator.vibrate) navigator.vibrate(30); return; }
        if (hit) err.textContent = "That code is not an Orbit machine's.";
      }
      setTimeout(look, 150);
    };
    look();
  };
  // ⏎ in the add fields adds
  keys.push({ isOpen: () => !!(document.activeElement && form.contains(document.activeElement) && document.activeElement.tagName === "INPUT"),
    onKey: (e, combo) => { if (combo !== "Enter") return false; add(); return true; } });
}
/* App → Connect to Server…: the app shows whichever orbit server it is pointed at (this Mac's, or one on a Linux box). */
async function connectServer() {
  if (!inApp()) { toast("In a browser, open the other server's URL (orbit url there)"); return; }
  const here = ["127.0.0.1", "localhost"].includes(location.hostname) ? "this Mac's server" : location.host;
  const v = await dialog({ title: "Connect to an orbit server", ok: "Connect", body: `Now: ${here}. Its agents keep running whichever server the app shows.`,
    fields: [{ key: "url", label: "URL (on that machine: orbit url); empty for this Mac's server", placeholder: "http://100.x.y.z:8770/?token=…" }],
    validate: v => v.url.trim() && !/^https?:\/\/[^/]+/.test(v.url.trim()) ? "A URL like http://100.x.y.z:8770/?token=…" :
                   v.url.trim() && !/^https?:\/\/(127\.0\.0\.1|localhost)[:/]/.test(v.url.trim()) && !/[?&]token=/.test(v.url) ? "The URL needs its ?token= (orbit url prints it)." : null });
  if (v) { saveDraft && saveDraft(); shellAsk("connect", v.url.trim()); }
}
window.connectServer = connectServer;

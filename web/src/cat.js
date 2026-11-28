"use strict";
/* ===================================================================== a theme's cat (themes.css .lazycat)
   The cat lying on the input (the Ginger cat theme: vendor/ginger-cat-lying.svg). A click pats it (it purrs); a drag
   picks it up by the scruff (vendor/ginger-cat-held.svg): it dangles, swings with the pull (squeezing its eyes shut
   when swung fast), and where it is let go it lands (a squash, a bounce) and lies down again. Let go near the input,
   it lies on the input again; elsewhere it stays there, in the window. Where it is: per device (LS "cat"). */
const CAT = { el: null, at: null, DOCK_GAP: 70, CLICK: 4, FAST: 1.6 };
function catPlace() {
  const el = CAT.el; if (!el) return;
  const p = LS.get("cat", null);
  const free = p && p.free && isFinite(p.x) && isFinite(p.y);
  el.classList.toggle("free", !!free);
  if (free) {
    const w = el.offsetWidth || 136, h = el.offsetHeight || 78;
    el.style.left = Math.max(0, Math.min(innerWidth - w, p.x * innerWidth - w / 2)) + "px";
    el.style.top = Math.max(0, Math.min(innerHeight - h, p.y * innerHeight - h)) + "px";
    el.style.right = "";
    if (el.parentElement !== document.body) document.body.append(el);
  } else {
    el.style.left = el.style.top = "";
    el.style.right = p && isFinite(p.right) ? p.right + "px" : "";
    const host = $("#composer"); if (host && el.parentElement !== host) host.prepend(el);
  }
}
async function themeLounger(t) {
  if (CAT.el || !t || !t.lounger || !$("#composer")) return;
  const el = CAT.el = document.createElement("div"); el.className = "lazycat"; el.setAttribute("aria-hidden", "true");
  try {
    const [lie, held] = await Promise.all([t.lounger, t.held].map(u => u ? fetch(u).then(r => r.text()) : ""));
    el.innerHTML = `<div class="lc-lie">${lie}</div>${held ? `<div class="lc-hang">${held}</div>` : ""}`;
  } catch (e) { CAT.el = null; return; }
  catPlace();
  addEventListener("resize", catPlace);
  el.addEventListener("pointerdown", catDown);
}
function catPat() {
  const el = CAT.el;
  el.classList.remove("happy"); void el.offsetWidth; el.classList.add("happy");
  clearTimeout(el._t); el._t = setTimeout(() => el.classList.remove("happy"), 1800);
}
function catDown(e) {
  if (e.button !== 0 || !e.target.closest("svg")) return;
  e.preventDefault();
  const el = CAT.el, x0 = e.clientX, y0 = e.clientY;
  const st = { held: false, x: x0, t: performance.now(), vx: 0, ang: 0, av: 0, raf: 0, fastAt: 0 };
  const pick = () => {
    st.held = true;
    el.classList.remove("happy", "landing");
    if (el.parentElement !== document.body) document.body.append(el);
    el.classList.add("free", "held");
    el.style.right = "";
    const swing = () => {  // a pendulum pulled by the drag's speed
      const target = Math.max(-38, Math.min(38, -st.vx * 22));
      st.av = (st.av + (target - st.ang) * .12) * .86; st.ang += st.av;
      const hang = el.querySelector(".lc-hang"); if (hang) hang.style.transform = `rotate(${st.ang.toFixed(2)}deg)`;
      st.vx *= .9;
      el.classList.toggle("moving", Math.abs(st.vx) > .25 || Math.abs(st.av) > .6);
      el.classList.toggle("fast", performance.now() - st.fastAt < 350);
      st.raf = requestAnimationFrame(swing);
    };
    st.raf = requestAnimationFrame(swing);
  };
  const follow = (cx, cy) => {  // the scruff under the pointer
    el.style.left = (cx - el.offsetWidth / 2) + "px";
    el.style.top = (cy - 6) + "px";
  };
  const move = ev => {
    if (ev.pointerId !== e.pointerId) return;
    if (!st.held) { if (Math.hypot(ev.clientX - x0, ev.clientY - y0) <= CAT.CLICK) return; pick(); }
    const now = performance.now(), dt = Math.max(8, now - st.t);
    st.vx = st.vx * .6 + ((ev.clientX - st.x) / dt) * .4; st.x = ev.clientX; st.t = now;
    if (Math.abs(st.vx) > CAT.FAST) st.fastAt = now;
    follow(ev.clientX, ev.clientY);
  };
  const up = ev => {
    if (ev.pointerId !== e.pointerId) return;
    removeEventListener("pointermove", move, true); removeEventListener("pointerup", up, true); removeEventListener("pointercancel", up, true);
    if (!st.held) { catPat(); return; }
    cancelAnimationFrame(st.raf);
    const hang = el.querySelector(".lc-hang"); if (hang) hang.style.transform = "";
    const hb = el.getBoundingClientRect();
    el.classList.remove("held", "moving", "fast");
    // where it lands: its feet where the dangling feet were, centred under the pointer
    const w = el.offsetWidth, h = el.offsetHeight, cx = ev.clientX, feet = Math.min(innerHeight, hb.bottom);
    const c = $("#composer"), cb = c && c.offsetParent ? c.getBoundingClientRect() : null;
    if (cb && Math.abs(feet - cb.top) < CAT.DOCK_GAP && cx > cb.left && cx < cb.right) {
      const right = Math.max(8, Math.min(cb.width - w - 8, cb.right - cx - w / 2));
      LS.set("cat", { free: false, right: Math.round(right) });
    } else LS.set("cat", { free: true, x: cx / innerWidth, y: feet / innerHeight });
    catPlace();
    void el.offsetWidth; el.classList.add("landing");
    clearTimeout(el._l); el._l = setTimeout(() => el.classList.remove("landing"), 700);
  };
  /* on the window: picked up, the cat moves out of the input (to the page), which ends a pointer capture */
  addEventListener("pointermove", move, true); addEventListener("pointerup", up, true); addEventListener("pointercancel", up, true);
}

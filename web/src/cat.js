"use strict";
/* ===================================================================== a theme's cat (themes.css .lazycat)
   The cat lying on the input (the Ginger cat theme: vendor/ginger-cat-lying.svg). A click pats it (it purrs); a drag
   picks it up by the scruff (vendor/ginger-cat-held.svg): the lying cat stretches up into the hanging one, which
   follows the pointer (a frame behind it, for weight) and swings with the pull (eyes shut tight when swung fast); let
   go, it drops, lands (a squash, a bounce) and lies down: on the input again when let go near it, else where it is.
   Where it lies: per device (LS "cat"). Coordinates: the page's zoom is on <html>, so a pointer's (client px) are the
   CSS px times rectScale(); the cat is placed in CSS px. */
const CAT = { el: null, DOCK_GAP: 70, CLICK: 4, FAST: 1.4, FOLLOW: .5, HANG_W: 84, HANG_TOP: 6 };
const catK = () => (typeof rectScale === "function" ? rectScale() : 1);
function catPlace() {
  const el = CAT.el; if (!el) return;
  const p = LS.get("cat", null), k = catK();
  const free = p && p.free && isFinite(p.x) && isFinite(p.y);
  el.classList.toggle("free", !!free);
  el.style.transform = "";
  if (free) {
    if (el.parentElement !== document.body) document.body.append(el);
    const w = el.offsetWidth || 136, h = el.offsetHeight || 78, vw = innerWidth / k, vh = innerHeight / k;
    el.style.left = Math.max(0, Math.min(vw - w, p.x * vw - w / 2)) + "px";
    el.style.top = Math.max(0, Math.min(vh - h, p.y * vh - h)) + "px";
    el.style.right = "";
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
/* A copy of what is shown, where it is, playing its way out (the lift's lying cat, the drop's hanging one) while the
   cat itself takes its next pose: the two overlap, so one pose turns into the other. */
function catGhost(layer, anim, origin, rot = 0) {
  const svg = layer.querySelector("svg"); if (!svg) return;
  const r = svg.getBoundingClientRect(), k = catK();
  const g = document.createElement("div"); g.className = "lc-ghost";
  g.style.cssText = `left:${r.left / k}px; top:${r.top / k}px; width:${r.width / k}px; height:${r.height / k}px; transform-origin:${origin}; animation:${anim};`;
  g.append(svg.cloneNode(true));
  if (rot) { g.firstChild.style.transformOrigin = "50% 4%"; g.firstChild.style.transform = `rotate(${rot}deg)`; }
  document.body.append(g);
  const done = () => g.remove();
  g.addEventListener("animationend", done); setTimeout(done, 700);
}
function catDown(e) {
  if (e.button !== 0 || !e.target.closest("svg")) return;
  e.preventDefault();
  const el = CAT.el, x0 = e.clientX, y0 = e.clientY;
  const st = { held: false, tx: 0, ty: 0, x: 0, y: 0, vx: 0, ang: 0, av: 0, raf: 0, fastAt: 0 };
  const hang = el.querySelector(".lc-hang"), lie = el.querySelector(".lc-lie");
  const frame = () => {  // the scruff eases to the pointer; the body swings with its speed (a pendulum, damped)
    const px = st.x;
    st.x += (st.tx - st.x) * CAT.FOLLOW; st.y += (st.ty - st.y) * CAT.FOLLOW;
    st.vx = st.vx * .7 + (st.x - px) * .3;
    el.style.transform = `translate3d(${st.x.toFixed(1)}px, ${st.y.toFixed(1)}px, 0)`;
    const target = Math.max(-36, Math.min(36, -st.vx * 2.2));
    st.av = (st.av + (target - st.ang) * .1) * .88; st.ang += st.av;
    if (hang) hang.style.transform = `rotate(${st.ang.toFixed(2)}deg)`;
    if (Math.abs(st.vx) > CAT.FAST * 10) st.fastAt = performance.now();
    el.classList.toggle("moving", Math.abs(st.vx) > 2 || Math.abs(st.av) > .5);
    el.classList.toggle("fast", performance.now() - st.fastAt < 300);
    st.raf = requestAnimationFrame(frame);
  };
  const pick = () => {
    st.held = true;
    const k = catK(), lr = lie.querySelector("svg").getBoundingClientRect();
    catGhost(lie, "lc-lift-out .42s ease-out forwards", `${(x0 - lr.left) / k}px ${(y0 - lr.top) / k}px`);
    el.classList.remove("happy", "landing");
    if (el.parentElement !== document.body) document.body.append(el);
    el.style.left = el.style.top = el.style.right = "";
    el.classList.add("free", "held");
    document.documentElement.classList.add("catdrag");
    st.x = st.tx = x0 / k; st.y = st.ty = y0 / k;
    st.raf = requestAnimationFrame(frame);
  };
  const move = ev => {
    if (ev.pointerId !== e.pointerId) return;
    if (!st.held) { if (Math.hypot(ev.clientX - x0, ev.clientY - y0) <= CAT.CLICK) return; pick(); }
    const k = catK(); st.tx = ev.clientX / k; st.ty = ev.clientY / k;
  };
  const up = ev => {
    if (ev.pointerId !== e.pointerId) return;
    removeEventListener("pointermove", move, true); removeEventListener("pointerup", up, true); removeEventListener("pointercancel", up, true);
    if (!st.held) { catPat(); return; }
    cancelAnimationFrame(st.raf);
    document.documentElement.classList.remove("catdrag");
    hang.style.transform = "";
    const k = catK(), hb = hang.querySelector("svg").getBoundingClientRect();
    catGhost(hang, "lc-drop-out .26s ease-in forwards", "50% 100%", st.ang);
    el.classList.remove("held", "moving", "fast");
    // where it lands: its feet where the hanging feet were, under the pointer
    const cx = ev.clientX, feet = Math.min(innerHeight, hb.bottom);
    const c = $("#composer"), cb = c && c.offsetParent ? c.getBoundingClientRect() : null;
    if (cb && Math.abs(feet - cb.top) < CAT.DOCK_GAP * k && cx > cb.left && cx < cb.right) {
      const w = 136, right = Math.max(8, Math.min(cb.width / k - w - 8, (cb.right - cx) / k - w / 2));
      LS.set("cat", { free: false, right: Math.round(right) });
    } else LS.set("cat", { free: true, x: cx / innerWidth, y: feet / innerHeight });
    catPlace();
    void el.offsetWidth; el.classList.add("landing");
    clearTimeout(el._l); el._l = setTimeout(() => el.classList.remove("landing"), 900);
  };
  /* on the window: picked up, the cat moves out of the input (to the page), which ends a pointer capture */
  addEventListener("pointermove", move, true); addEventListener("pointerup", up, true); addEventListener("pointercancel", up, true);
}

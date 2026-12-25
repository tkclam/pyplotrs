// Interactive viewer for 3D figures saved as HTML. Expects `FIG` (the payload
// from Axes3D._payload) to be defined. The projection mirrors axes3d.py.
const FONT = "'PyplotrsBody',Arial,Helvetica,'Liberation Sans',system-ui,sans-serif";
const CORNERS = [];
for (const sx of [-0.5, 0.5]) for (const sy of [-0.5, 0.5]) for (const sz of [-0.5, 0.5]) CORNERS.push([sx, sy, sz]);
// The projected unit cube's bbox spans at most its space diagonal along either
// screen axis; fitting to this constant keeps the scale fixed while orbiting.
const CUBE_DIAG = Math.sqrt(3);

const sub = (a, b) => [a[0]-b[0], a[1]-b[1], a[2]-b[2]];
const dot = (a, b) => a[0]*b[0] + a[1]*b[1] + a[2]*b[2];
const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
function rgba(c){ return "rgba(" + c[0] + "," + c[1] + "," + c[2] + "," + ((c.length > 3 ? c[3] : 255)/255) + ")"; }
const LINE = 1.15;  // line height, relative to the font size
const GAP = 3.5;  // between an edge of the cube, its tick labels and its label

function lines(s){ return String(s).replace(/\$/g, "").split(/\r\n|\r|\n/); }

// Draw a label line by line; `y` is where the middle of the first line goes.
function drawLines(ctx, text, x, y, size, align){
  ctx.textAlign = align; ctx.textBaseline = "middle";
  lines(text).forEach((s, i) => ctx.fillText(s, x, y + i*size*LINE));
}

const touch = (a, b, gap) =>
  a.x < b.x + b.w + gap && b.x < a.x + a.w + gap && a.y < b.y + b.h + gap && b.y < a.y + a.h + gap;

// A box with sides 2*half, moved from `at` along `n` until it is past the edge
// there and clear of `boxes`; see _boxed in axes3d.py.
function boxed(at, n, half, boxes){
  let out = GAP + Math.abs(n[0])*half[0] + Math.abs(n[1])*half[1];
  const spans = boxes.map(b => {
    let lo = 0, hi = Infinity;
    [[b.x, b.w], [b.y, b.h]].forEach(([start, size], i) => {
      const mid = start + size/2 - at[i], reach = size/2 + half[i] + GAP;
      if (Math.abs(n[i]) > 1e-9){
        const u = (mid - reach)/n[i], v = (mid + reach)/n[i];
        lo = Math.max(lo, Math.min(u, v)); hi = Math.min(hi, Math.max(u, v));
      } else if (Math.abs(mid) >= reach) hi = lo;
    });
    return [lo, hi];
  });
  for (const [lo, hi] of spans.sort((a, b) => a[0] - b[0])) if (lo < out && out < hi) out = hi;
  return { x: at[0] + n[0]*out - half[0], y: at[1] + n[1]*out - half[1], w: 2*half[0], h: 2*half[1] };
}

function camera(elev, azim){
  const e = elev*Math.PI/180, a = azim*Math.PI/180;
  const dir = [Math.cos(e)*Math.cos(a), Math.cos(e)*Math.sin(a), Math.sin(e)];
  const right = [-Math.sin(a), Math.cos(a), 0];
  return { dir, right, up: cross(dir, right) };
}
const viewOf = (cam, p) => [dot(p, cam.right), dot(p, cam.up), dot(p, cam.dir)];

function drawMarker(ctx, cx, cy, d, shape, fc, ec){
  const r = d/2;
  ctx.lineJoin = "round"; ctx.lineCap = "round";
  if (shape === "+" || shape === "x"){
    ctx.strokeStyle = rgba(ec || fc); ctx.lineWidth = 1; ctx.beginPath();
    if (shape === "+"){ ctx.moveTo(cx-r, cy); ctx.lineTo(cx+r, cy); ctx.moveTo(cx, cy-r); ctx.lineTo(cx, cy+r); }
    else { ctx.moveTo(cx-r, cy-r); ctx.lineTo(cx+r, cy+r); ctx.moveTo(cx-r, cy+r); ctx.lineTo(cx+r, cy-r); }
    ctx.stroke(); return;
  }
  ctx.beginPath();
  if (shape === "s"){ ctx.rect(cx-r, cy-r, 2*r, 2*r); }
  else if (shape === "^"){ const s = r*0.95; ctx.moveTo(cx, cy-r); ctx.lineTo(cx+s, cy+r*0.8); ctx.lineTo(cx-s, cy+r*0.8); ctx.closePath(); }
  else if (shape === "v"){ const s = r*0.95; ctx.moveTo(cx, cy+r); ctx.lineTo(cx-s, cy-r*0.8); ctx.lineTo(cx+s, cy-r*0.8); ctx.closePath(); }
  else if (shape === "D"){ ctx.moveTo(cx, cy-r); ctx.lineTo(cx+r*0.8, cy); ctx.lineTo(cx, cy+r); ctx.lineTo(cx-r*0.8, cy); ctx.closePath(); }
  else { ctx.arc(cx, cy, r, 0, 2*Math.PI); }
  ctx.fillStyle = rgba(fc); ctx.fill();
  if (ec){ ctx.strokeStyle = rgba(ec); ctx.lineWidth = 1; ctx.stroke(); }
}

// As `arrow` in threed.rs: the head is a cone, seen as its tip and its round base.
function drawArrow(ctx, from, to, rise, color, width, head){
  const dx = to[0]-from[0], dy = to[1]-from[1];
  const seen = Math.hypot(dx, dy), length = Math.hypot(seen, rise);
  if (!(length > 0)) return;
  const ux = seen > 0 ? dx/seen : 1, uy = seen > 0 ? dy/seen : 0;
  const wide = 0.44*head, high = Math.min(head, length)*seen/length, flat = wide*Math.abs(rise)/length;
  const bx = to[0] - ux*high, by = to[1] - uy*high;
  if (width > 0){
    ctx.lineCap = "butt"; ctx.strokeStyle = rgba(color); ctx.lineWidth = width;
    ctx.beginPath(); ctx.moveTo(from[0], from[1]); ctx.lineTo(bx, by); ctx.stroke(); ctx.lineCap = "round";
  }
  ctx.beginPath();
  const start = high > flat ? Math.acos(flat/high) : 0;
  if (start) ctx.moveTo(to[0], to[1]);
  ctx.ellipse(bx, by, flat, wide, Math.atan2(uy, ux), start, 2*Math.PI - start);
  ctx.closePath(); ctx.fillStyle = rgba(color); ctx.fill();
}

class Plot3D {
  constructor(canvas, data){
    this.cv = canvas; this.ctx = canvas.getContext("2d"); this.d = data;
    this.elev0 = data.elev; this.azim0 = data.azim;
    this.reset();
    this._bind();
  }
  reset(){ this.elev = this.elev0; this.azim = this.azim0; this.zoom = 1; this.panx = 0; this.pany = 0; this.schedule(); }

  resize(){
    const dpr = window.devicePixelRatio || 1;
    const w = this.cv.clientWidth, h = this.cv.clientHeight;
    this.cv.width = Math.round(w*dpr); this.cv.height = Math.round(h*dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.W = w; this.H = h; this.schedule();
  }

  // Build the per-frame projection closure from the current camera state.
  _proj(){
    const d = this.d, cam = camera(this.elev, this.azim);
    const titleH = d.title ? d.theme.title_size*1.9 : 6;
    const x0 = 6, y0 = titleH, pw = Math.max(this.W - 12, 1), ph = Math.max(this.H - titleH - 6, 1);
    let minx = Infinity, maxx = -Infinity, miny = Infinity, maxy = -Infinity;
    for (const c of CORNERS){ const s = viewOf(cam, c); minx = Math.min(minx, s[0]); maxx = Math.max(maxx, s[0]); miny = Math.min(miny, s[1]); maxy = Math.max(maxy, s[1]); }
    // Fit to a fixed reference (not the per-frame bbox) so the zoom level stays
    // constant as you orbit — the cube never overflows because its projected
    // bbox is at most CUBE_DIAG on either axis.
    const scale = Math.min(pw, ph) / CUBE_DIAG * d.theme.cube_fill * this.zoom;
    const ccx = x0 + pw/2 + this.panx, ccy = y0 + ph/2 + this.pany;
    const scx = (minx + maxx)/2, scy = (miny + maxy)/2;
    const toDev = (sx, sy) => [ccx + (sx - scx)*scale, ccy - (sy - scy)*scale];
    const projn = p => { const s = viewOf(cam, p); const dv = toDev(s[0], s[1]); return [dv[0], dv[1], s[2]]; };
    return { cam, scale, projn, depth: p => viewOf(cam, p)[2], center: toDev(0, 0) };
  }

  draw(){
    const ctx = this.ctx, d = this.d, P = this._proj();
    ctx.clearRect(0, 0, this.W, this.H);
    ctx.fillStyle = rgba(d.theme.bg); ctx.fillRect(0, 0, this.W, this.H);
    ctx.lineJoin = "round"; ctx.lineCap = "round";
    const pj = p => P.projn(p);

    // Back walls: the farther plane of each axis-aligned pair.
    const zb = P.depth([0,0,-0.5]) < P.depth([0,0,0.5]) ? -0.5 : 0.5;
    const xb = P.depth([-0.5,0,0]) < P.depth([0.5,0,0]) ? -0.5 : 0.5;
    const yb = P.depth([0,-0.5,0]) < P.depth([0,0.5,0]) ? -0.5 : 0.5;

    const pane = (a, b, c, e) => {
      const q = [pj(a), pj(b), pj(c), pj(e)];
      ctx.beginPath(); ctx.moveTo(q[0][0], q[0][1]);
      for (let i = 1; i < 4; i++) ctx.lineTo(q[i][0], q[i][1]);
      ctx.closePath(); ctx.fillStyle = rgba(d.theme.pane_fill); ctx.fill();
      ctx.strokeStyle = rgba(d.theme.pane_edge); ctx.lineWidth = 0.8; ctx.stroke();
    };
    const grid = (a, b) => { const p = pj(a), q = pj(b); ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); ctx.strokeStyle = rgba(d.theme.grid); ctx.lineWidth = 0.6; ctx.stroke(); };

    pane([-0.5,-0.5,zb], [0.5,-0.5,zb], [0.5,0.5,zb], [-0.5,0.5,zb]);
    for (const [nx] of d.xticks) grid([nx,-0.5,zb], [nx,0.5,zb]);
    for (const [ny] of d.yticks) grid([-0.5,ny,zb], [0.5,ny,zb]);
    pane([xb,-0.5,-0.5], [xb,0.5,-0.5], [xb,0.5,0.5], [xb,-0.5,0.5]);
    for (const [ny] of d.yticks) grid([xb,ny,-0.5], [xb,ny,0.5]);
    for (const [nz] of d.zticks) grid([xb,-0.5,nz], [xb,0.5,nz]);
    pane([-0.5,yb,-0.5], [0.5,yb,-0.5], [0.5,yb,0.5], [-0.5,yb,0.5]);
    for (const [nx] of d.xticks) grid([nx,yb,-0.5], [nx,yb,0.5]);
    for (const [nz] of d.zticks) grid([-0.5,yb,nz], [0.5,yb,nz]);

    this._marks(ctx, d.marks, P);

    this._labels(ctx, d, P, zb);
    if (d.legend) this._legend(ctx, d.legend);
  }

  // Every point, segment and face of every mark, farthest first.
  _marks(ctx, marks, P){
    const prims = [];
    for (const m of marks){
      const v = m.verts.map(P.projn);
      let along = 0;  // so that dashes run on from one segment to the next
      m.items.forEach((item, i) => {
        const q = item.map(k => v[k]);
        prims.push({ z: q.reduce((s, p) => s + p[2], 0)/q.length, m, q, along, color: m.colors ? m.colors[i] : m.color });
        if (m.kind === "seg") along += Math.hypot(q[1][0]-q[0][0], q[1][1]-q[0][1]);
      });
    }
    prims.sort((a, b) => a.z - b.z);
    for (const { m, q, along, color } of prims){
      if (m.kind === "pt"){ drawMarker(ctx, q[0][0], q[0][1], m.size, m.marker, color, m.edge); continue; }
      if (m.kind === "arrow"){ drawArrow(ctx, q[0], q[1], (q[1][2]-q[0][2])*P.scale, color, m.width, m.size); continue; }
      ctx.beginPath();
      q.forEach((p, i) => i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]));
      if (m.kind === "seg"){
        ctx.setLineDash(m.dash || []); ctx.lineDashOffset = along;
        ctx.strokeStyle = rgba(color); ctx.lineWidth = m.width; ctx.stroke(); ctx.setLineDash([]);
        continue;
      }
      ctx.closePath(); ctx.fillStyle = rgba(color); ctx.fill();
      // An opaque face without an edge gets a hairline of its own color, so no seam shows.
      if (m.edge || color[3] === 255){ ctx.strokeStyle = rgba(m.edge || color); ctx.lineWidth = m.edge ? m.width : 0.4; ctx.stroke(); }
    }
  }

  _labels(ctx, d, P, zb){
    const yEdge = P.projn([0,-0.5,zb])[1] >= P.projn([0,0.5,zb])[1] ? -0.5 : 0.5;
    const xEdge = P.projn([-0.5,0,zb])[1] >= P.projn([0.5,0,zb])[1] ? -0.5 : 0.5;
    let zc = [[-0.5,-0.5],[0.5,-0.5],[0.5,0.5],[-0.5,0.5]], zEdge = zc[0], best = Infinity;
    for (const c of zc){ const x = P.projn([c[0], c[1], 0])[0]; if (x < best){ best = x; zEdge = c; } }
    // As Axes3D._letters: each label is pushed out from its edge by its own
    // size, and none stands over another.
    const ts = d.theme.tick_size, as = d.theme.axis_size, shown = [], names = [];
    ctx.fillStyle = rgba(d.theme.text);
    const measured = (at, n, text, size, boxes) => {
      ctx.font = size + "px " + FONT;
      const rows = lines(text), w = Math.max(...rows.map(s => ctx.measureText(s).width));
      return { text, size, n: rows.length, ...boxed(at, n, [w/2, rows.length*size*LINE/2], boxes) };
    };
    for (const [point, ticks, name] of [
      [t => [t, yEdge, zb], d.xticks, d.xlabel],
      [t => [xEdge, t, zb], d.yticks, d.ylabel],
      [t => [zEdge[0], zEdge[1], t], d.zticks, d.zlabel],
    ]){
      const a = P.projn(point(-0.5)), b = P.projn(point(0.5)), mid = P.projn(point(0));
      const length = Math.hypot(b[0]-a[0], b[1]-a[1]);
      if (length < ts) continue;  // seen end on
      let n = [(a[1]-b[1])/length, (b[0]-a[0])/length];
      if (n[0]*(mid[0]-P.center[0]) + n[1]*(mid[1]-P.center[1]) < 0) n = [-n[0], -n[1]];
      const row = ticks.map(([t, text]) => measured(P.projn(point(t)), n, text, ts, []));
      let step = 1;
      while (step < row.length && row.some((r, i) => i % step === 0 && row[i + step] && touch(r, row[i + step], 2))) step++;
      const taken = shown.slice();
      row.forEach((r, i) => { if (i % step === 0 && !taken.some(o => touch(r, o, 2.5))) shown.push(r); });
      if (name) names.push([mid, n, name]);
    }
    for (const [at, n, name] of names) shown.push(measured(at, n, name, as, shown));
    for (const s of shown){
      ctx.font = s.size + "px " + FONT;
      drawLines(ctx, s.text, s.x + s.w/2, s.y + s.size*LINE/2, s.size, "center");
    }
    if (d.title){
      ctx.fillStyle = rgba(d.theme.text); ctx.font = d.theme.title_size + "px " + FONT;
      const at = { left: 4 + (d.letter ? 2*d.theme.title_size : 0), center: this.W/2, right: this.W - 4 };
      drawLines(ctx, d.title, at[d.title_loc], 4 + d.theme.title_size/2, d.theme.title_size, d.title_loc);
    }
    if (d.letter){
      ctx.fillStyle = rgba(d.theme.text); ctx.font = "bold " + d.theme.title_size + "px " + FONT;
      drawLines(ctx, d.letter, 4, 4 + d.theme.title_size/2, d.theme.title_size, "left");
    }
  }

  _legend(ctx, lg){
    const pad = 6, gap = 5, sw = 22, fs = this.d.theme.tick_size + 1;
    ctx.font = fs + "px " + FONT; ctx.textBaseline = "middle";
    const rows = lg.entries.map(e => lines(e.label));
    const tw = Math.max(0, ...rows.flat().map(s => ctx.measureText(s).width));
    const rh = rows.map(r => fs*(1 + (r.length - 1)*LINE) + 5);
    const bw = pad*2 + sw + 6 + tw, bh = pad*2 + rh.reduce((a, b) => a + b, 0);
    const inset = 6, loc = lg.loc || "upper right";
    const bx = loc.includes("left") ? inset : this.W - inset - bw;
    const by = loc.includes("lower") ? this.H - inset - bh : inset;
    ctx.fillStyle = rgba(this.d.theme.legend_fill); ctx.strokeStyle = rgba(this.d.theme.legend_edge); ctx.lineWidth = 1;
    ctx.beginPath(); ctx.rect(bx, by, bw, bh); ctx.fill(); ctx.stroke();
    ctx.setLineDash([]);
    let top = by + pad;
    lg.entries.forEach((e, i) => {
      const cy = top + (fs + 5)/2, x = bx + pad;
      top += rh[i];
      if (e.kind === "marker"){ drawMarker(ctx, x + sw/2, cy, 9, e.marker || "o", e.color, null); }
      else if (e.kind === "patch"){ ctx.fillStyle = rgba(e.color); ctx.fillRect(x, cy - 4, sw, 8); }
      else { ctx.strokeStyle = rgba(e.color); ctx.lineWidth = 2; ctx.setLineDash(e.dash || []); ctx.beginPath(); ctx.moveTo(x, cy); ctx.lineTo(x + sw, cy); ctx.stroke(); ctx.setLineDash([]); }
      ctx.fillStyle = rgba(this.d.theme.text); drawLines(ctx, e.label, x + sw + 6, cy, fs, "left");
    });
  }

  schedule(){ if (this._raf) return; this._raf = requestAnimationFrame(() => { this._raf = 0; this.draw(); }); }

  _bind(){
    const cv = this.cv;
    cv.addEventListener("contextmenu", e => e.preventDefault());
    cv.addEventListener("pointerdown", e => {
      cv.setPointerCapture(e.pointerId); this._drag = true; this._px = e.offsetX; this._py = e.offsetY;
      this._pan = e.shiftKey || e.button === 1 || e.button === 2;
    });
    cv.addEventListener("pointermove", e => {
      if (!this._drag) return;
      const dx = e.offsetX - this._px, dy = e.offsetY - this._py; this._px = e.offsetX; this._py = e.offsetY;
      if (this._pan){ this.panx += dx; this.pany += dy; }
      else { this.azim += dx*0.4; this.elev = Math.max(-89.9, Math.min(89.9, this.elev - dy*0.4)); }
      this.schedule();
    });
    const end = e => { this._drag = false; try { cv.releasePointerCapture(e.pointerId); } catch (_){} };
    cv.addEventListener("pointerup", end); cv.addEventListener("pointercancel", end);
    cv.addEventListener("wheel", e => { e.preventDefault(); this.zoom = Math.max(0.2, Math.min(8, this.zoom * Math.exp(-e.deltaY*0.0015))); this.schedule(); }, { passive: false });
    cv.addEventListener("dblclick", () => this.reset());
  }
}

function boot(){
  // Wait for the embedded body webfont so canvas labels are drawn with the
  // exact font the figure was laid out with (not a viewer-dependent fallback).
  const fontReady = (document.fonts && document.fonts.load)
    ? document.fonts.load("16px 'PyplotrsBody'").catch(() => {})
    : Promise.resolve();
  fontReady.then(_boot);
}

function _boot(){
  const plots = [...document.querySelectorAll("canvas.pyplotrs3d")].map((cv, i) => new Plot3D(cv, FIG.axes[i]));
  const sizeAll = () => plots.forEach(p => p.resize());
  sizeAll();
  window.addEventListener("resize", sizeAll);
}
window.addEventListener("DOMContentLoaded", boot);

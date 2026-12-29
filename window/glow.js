// The shape in the window: the same dots as in blackbird-bar.swift, moved by your voice in the same way (change both together).
// It lies over the page, takes no clicks and floats to wherever #mic is; it stands still when nothing has happened for a while.
const TONES = {  // light and shade on something dark, then on something light
  moon: ["#f4f5f7", "#8d949f", "#2a2d33", "#7d838d"], mist: ["#cfe0ee", "#6d8ba6", "#2f4a63", "#86a0b6"], sage: ["#d3e4d6", "#759a83", "#2f5040", "#87a694"],
  dawn: ["#f6dccb", "#c08f7c", "#7a4636", "#c49a88"], lilac: ["#ddd6f0", "#8d81b8", "#4b3f78", "#9d93c0"], lagoon: ["#c4e6e4", "#5b999f", "#1f565c", "#7db0b4"] };
export const tone = (name, dark) => (TONES[name] ?? TONES.mist).slice(dark ? 0 : 2);
export const dye = name => `linear-gradient(135deg, ${TONES[name][0]}, ${TONES[name][1]})`;
const SHAPES = ["veil", "drift", "dune"];
// how much further each wave goes, how far up it lifts quiet words, how much more it gives when you begin again
const MOTIONS = { gentle: [1, 1, 0], lively: [1.7, .75, .35], strong: [2.5, .6, .6] };
const FIT = 132 / 172, ROOM = 420;  // the shape in the room it has when you are loud; the canvas, in points

const NOISE = `
vec4 pm(vec4 x){return mod(((x*34.)+1.)*x,289.);}
float sn(vec3 v){const vec2 C=vec2(1./6.,1./3.);const vec4 D=vec4(0.,.5,1.,2.);
 vec3 i=floor(v+dot(v,C.yyy)),x0=v-i+dot(i,C.xxx),g=step(x0.yzx,x0.xyz),l=1.-g,i1=min(g.xyz,l.zxy),i2=max(g.xyz,l.zxy);
 vec3 x1=x0-i1+C.xxx,x2=x0-i2+2.*C.xxx,x3=x0-1.+3.*C.xxx;i=mod(i,289.);
 vec4 p=pm(pm(pm(i.z+vec4(0.,i1.z,i2.z,1.))+i.y+vec4(0.,i1.y,i2.y,1.))+i.x+vec4(0.,i1.x,i2.x,1.));
 vec3 ns=(1./7.)*D.wyz-D.xzx;vec4 j=p-49.*floor(p*ns.z*ns.z),x_=floor(j*ns.z),y_=floor(j-7.*x_),x=x_*ns.x+ns.yyyy,y=y_*ns.x+ns.yyyy,h=1.-abs(x)-abs(y);
 vec4 b0=vec4(x.xy,y.xy),b1=vec4(x.zw,y.zw),s0=floor(b0)*2.+1.,s1=floor(b1)*2.+1.,sh=-step(h,vec4(0.));
 vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy,a1=b1.xzyw+s1.xzyw*sh.zzww;
 vec3 p0=vec3(a0.xy,h.x),p1=vec3(a0.zw,h.y),p2=vec3(a1.xy,h.z),p3=vec3(a1.zw,h.w);
 vec4 n=1.79284291400159-.85373472095314*vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3));p0*=n.x;p1*=n.y;p2*=n.z;p3*=n.w;
 vec4 m=max(.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.);m*=m;return 42.*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));}
vec3 vn(vec3 p){return vec3(sn(p),sn(p+vec3(17.3,4.1,9.2)),sn(p+vec3(-8.7,31.4,2.6)));}
mat3 ry(float a){float c=cos(a),s=sin(a);return mat3(c,0.,-s,0.,1.,0.,s,0.,c);}
mat3 rx(float a){float c=cos(a),s=sin(a);return mat3(1.,0.,0.,0.,c,s,0.,-s,c);}`;
const HEAD = `#version 300 es
precision highp float; precision highp int; uniform float T, S, D, V, W, G, L, F, Q, P[33]; uniform vec3 A, B; uniform int K;`;  // time, size, dark, voice, work, gone, lively, fit, strength, what you said; light tone, shade, shape
const VERTEX = HEAD + NOISE + `
in vec4 q; out float a; out float h;
float heard(float ago) { float x = clamp(ago, 0., 1.) * 18.; int i = int(x); return .4 * V + .75 * mix(P[i], P[i + 1], smoothstep(0., 1., x - float(i))); }
vec3 fold(vec3 p, float t, float wave) {
  vec3 w = vn(p * .55 + vec3(0., t * .5, 0.)), d = vn(p * .74 + w * .24 + vec3(t * .4, 0., -t * .3));
  return p * (1. + wave * (.09 * (.5 + .5 * L) + .08 * L * sn(p * 1.15 + T * .9))) + d * (.17 + .05 * W + .05 * L * V);
}
vec3 dune(vec3 p, float t) {
  float n = sn(p * .72 + vn(p * .5 + t * .3) * .40 + vec3(0., t * .35, t * .2)), wave = heard(p.y * .42 + .5);
  return p * (1. - (.40 - .06 * V) * smoothstep(-.25, .85, n) + wave * (.06 * (.5 + .5 * L) + .09 * L * sn(p * 1.1 + T * .9)));
}
void main() {
  float t = T, rnd = q.w, more = max(W, V) + V * (.5 * W + .6 * (L - 1.)); vec3 p;
  if (K == 0) {
    mat3 m = ry(t * .09) * rx(.35); vec3 n = m * q.xyz; float wave = heard(q.y * .5 + .5); p = m * fold(q.xyz, t * .34, wave);
    float rim = pow(max(0., 1. - abs(n.z)), 1.35); a = (.05 + .46 * rim * (.75 + .25 * W)) * (1. + .75 * wave); h = rim * .75 + .3 * rnd + .25 * wave; p *= .655 + .045 * more + .01 * V;
  } else if (K == 1) {
    float th = q.x * 6.2831853, v = q.y * 2. - 1., tt = t * .3; vec3 c = vec3(cos(th), sin(th), 0.), o = vec3(c.xy * 1.05, v * .62), w = vn(o + vec3(0., 0., tt));
    float wave = heard(abs(atan(c.x, -c.y)) / 3.1415927);
    float r = .65 + .03 * more + .075 * v * (1. + .7 * wave) + (.15 - .04 * wave) * w.x + .03 * sn(o * 1.9 - tt * 1.3) + wave * (.045 * (.5 + .5 * L) + .055 * L * sn(vec3(c.xy * 1.1, t * .9)));
    p = c * r; p.z = .2 * w.y + .1 * v; p.xy += .03 * vn(o * 1.6 + tt).xy; p = rx(-.18) * p;
    float run = max(0., .5 + .5 * cos(th - t * (.22 + .16 * W) + .7 * sin(t * .13))), grain = .4 + .6 * rnd;
    a = mix(mix(.045, .40, pow(run, 1.8)) * grain, .26 * grain, .55 * V) * (1. + .8 * wave); h = run * .75 + .3 * rnd + .25 * wave;
  } else {
    vec3 s = q.xyz; mat3 m = ry(t * .07) * rx(.25); float tt = t * .42, e = .035; vec3 o = dune(s, tt);
    vec3 u = normalize(cross(s, abs(s.y) < .9 ? vec3(0., 1., 0.) : vec3(1., 0., 0.))), v = cross(s, u);
    vec3 n = normalize(cross(dune(normalize(s + u * e), tt) - o, dune(normalize(s + v * e), tt) - o)); if (dot(n, s) < 0.) n = -n;
    p = m * o; n = m * n; float lit = max(dot(n, normalize(vec3(-.55 + .35 * sin(t * .16), .62, .55))), 0.), rim = pow(1. - max(n.z, 0.), 3.);
    a = smoothstep(-.06, .22, n.z) * (.07 + .62 * lit * lit + .16 * rim) * (.35 + .65 * rnd) * (1. + .8 * heard(s.y * .42 + .5)); h = lit * .85 + .2 * rnd; p *= .755 + .045 * more;
  }
  float go = smoothstep(rnd * .45, 1., G); p += go * go * (vn(p * 1.7 + 3.) * .55 + normalize(p + 1e-4) * .35); a *= 1. - smoothstep(.1, .95, go);
  float z = 1. + p.z * .16; gl_Position = vec4(p.xy * z * .98 * F, 0., 1.);
  gl_PointSize = max(S * (K == 2 ? .0040 : .0038) * (.75 + .5 * rnd) * z, 1.1) + .6; a *= Q; h = clamp(h, 0., 1.);
}`;
const FRAGMENT = HEAD + `
in float a; in float h; out vec4 o;
void main() { float m = a * (1. - smoothstep(.55, 1., length(gl_PointCoord - .5) * 2.)); o = vec4(mix(B, A, h) * m, m * mix(1., .72, D)); }`;

const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255);
const ease = (was, goal, dt, seconds) => was + (goal - was) * (1 - Math.exp(-dt / seconds));
const calm = matchMedia("(prefers-reduced-motion: reduce)"), night = matchMedia("(prefers-color-scheme: dark)");

let gl = null, at, meshes, canvas, spot, frame = 0, last = 0, awake = 0, odd = false;
const want = { shape: "veil", color: "mist", motion: "lively", listening: false, busy: false, on: true };  // what the page says
const look = { t: Math.random() * 400, voice: 0, work: 0, gone: 1, lively: 1.7, near: 0, drawn: "veil", light: null, shade: null };
let loud = 0, heardAt = 0, swell = 0, silent = 9, again = 0, clock = 0, demo = 0;
const trail = new Float32Array(66), past = new Float32Array(33);
let key = "", shown = null, off = { x: 0, y: 0, size: 0 };

function build() {
  gl = canvas.getContext("webgl2", { premultipliedAlpha: true, antialias: false, powerPreference: "low-power" });
  if (!gl || gl.isContextLost()) { gl = null; return false; }
  const program = gl.createProgram();
  for (const [kind, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
    const part = gl.createShader(kind);
    gl.shaderSource(part, source);
    gl.compileShader(part);
    gl.attachShader(program, part);
  }
  gl.bindAttribLocation(program, 0, "q");
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) { console.error(gl.getProgramInfoLog(program)); gl = null; return false; }
  at = Object.fromEntries(["T", "S", "D", "V", "W", "G", "L", "F", "Q", "P", "A", "B", "K"].map(name => [name, gl.getUniformLocation(program, name)]));
  meshes = [26000, 26000, 44000].map((count, shape) => {
    const dots = Array.from({ length: count }, (_, i) => {
      const y = shape ? Math.random() * 2 - 1 : 1 - 2 * (i + .5) / count, round = shape ? Math.random() * 2 * Math.PI : i * 2.399963229728653, wide = Math.sqrt(1 - y * y);
      return shape === 1 ? [Math.random(), Math.random(), 0, Math.random()] : [Math.cos(round) * wide, y, Math.sin(round) * wide, Math.random()];
    });
    for (let i = count - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [dots[i], dots[j]] = [dots[j], dots[i]]; }  // so that the first few thousand already show the whole shape
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(dots.flat()), gl.STATIC_DRAW);
    return { buffer, count };
  });
  gl.enable(gl.BLEND);
  gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
  gl.enableVertexAttribArray(0);
  gl.useProgram(program);
  return true;
}

/** As Moves in blackbird-bar.swift: up with a syllable quickly, down gently, and faster while you talk. */
function move(dt, now) {
  const still = calm.matches, [more, lift, kick] = MOTIONS[want.motion] ?? MOTIONS.lively, pretended = now < demo ? now / 1000 % 1.9 : 9;
  const said = pretended < 1.2 ? Math.max(0, Math.sin(pretended * 15)) * (.55 + .45 * Math.sin(pretended * 4.1)) : want.listening && now - heardAt < 600 ? loud : 0;
  if (said > .2 && silent > .45) again = 1;
  silent = said > .2 ? 0 : silent + dt;
  again = ease(again, 0, dt, .5);
  const voice = still ? Math.min(said, .25) : said ** lift * (1 + kick * again);
  look.voice = ease(look.voice, voice, dt, voice > look.voice ? .06 : .24);
  swell = ease(swell, voice, dt, voice > swell ? .35 : .9);
  look.work = ease(look.work, want.busy ? 1 : 0, dt, 1);
  look.lively = ease(look.lively, still ? 1 : more, dt, .3);
  look.near = ease(look.near, spot.matches(":hover, :focus-visible") || want.listening || want.busy ? 1 : 0, dt, .15);
  const asleep = Math.max(0, 1 - Math.max(0, now - awake - REST) / 2500);  // slower and slower, then it stands still
  look.t += dt * (still ? 0 : Math.max((.4 + .15 * (want.listening ? 1 : 0)) * asleep + (.95 + .4 * more) * swell, look.work));
  for (clock += dt * 60; clock >= 1; clock--) { trail.copyWithin(1, 0); trail[0] = still ? 0 : look.voice; }
  for (let i = 0; i < 33; i++) { const x = Math.min(64.9, i * 2 + clock), n = Math.floor(x); past[i] = trail[n] + (trail[n + 1] - trail[n]) * (x - n); }
  const leaves = !want.on || look.drawn !== want.shape;
  look.gone = still ? (leaves ? 1 : 0) : Math.min(1, Math.max(0, look.gone + (leaves ? dt / .45 : -dt / .8)));
  if (look.gone === 1 && want.on) look.drawn = want.shape;
  const goal = tone(want.color, night.matches).slice(0, 2).map(rgb);
  look.light = look.light ? look.light.map((c, i) => ease(c, goal[0][i], dt, .25)) : goal[0];
  look.shade = look.shade ? look.shade.map((c, i) => ease(c, goal[1][i], dt, .25)) : goal[1];
  return asleep > 0 || want.listening || want.busy || leaves || look.gone > 0 || now < demo;
}
const REST = 20000;

function draw(now) {
  frame = 0;
  const quick = want.listening || want.busy || now < demo || Math.abs(off.size) + Math.abs(off.y) > .5 || look.gone > 0;
  odd = !odd;
  if (!quick && odd && last) { frame = requestAnimationFrame(draw); return; }  // thirty pictures a second are enough for something that slow
  const dt = last ? Math.min(.05, (now - last) / 1000) : 1 / 60, goes = move(dt, now);
  last = now;
  // where it is: exactly on its place, or still on the way there from where it was
  const box = spot.getBoundingClientRect(), here = { x: box.x + box.width / 2, y: box.y + box.height / 2, size: box.width };
  const place = document.body.className + document.body.dataset.view + Math.round(here.size);
  if (place !== key && shown && !calm.matches) for (const k in off) off[k] = shown[k] - here[k];
  key = place;
  for (const k in off) off[k] = ease(off[k], 0, dt, .13);
  shown = { x: here.x + off.x, y: here.y + off.y, size: here.size + off.size };
  const scale = Math.min(devicePixelRatio, 2), all = ROOM * scale, size = shown.size * scale * (spot.matches(":active") ? .97 : 1), room = Math.round(Math.min(all, size / FIT));
  if (canvas.width !== all) canvas.width = canvas.height = all;
  canvas.style.translate = `${shown.x - ROOM / 2}px ${shown.y - ROOM / 2}px`;
  const shape = SHAPES.indexOf(look.drawn), few = Math.min(1, (size / 560) ** 1.15), count = Math.min(meshes[shape].count, Math.floor([30000, 30000, 60000][shape] * few));
  gl.viewport(0, 0, all, all);
  gl.clear(gl.COLOR_BUFFER_BIT);
  gl.viewport(Math.round((all - room) / 2), Math.round((all - room) / 2), room, room);
  gl.bindBuffer(gl.ARRAY_BUFFER, meshes[shape].buffer);
  gl.vertexAttribPointer(0, 4, gl.FLOAT, false, 0, 0);
  for (const [name, value] of [["T", look.t], ["S", size], ["D", night.matches ? 1 : 0], ["V", look.voice], ["W", look.work], ["G", look.gone], ["L", look.lively], ["F", FIT],
    ["Q", Math.min(1.25, .82 + .4 * (1 - few)) * (spot.disabled ? .45 : .8 + .2 * look.near)]]) gl.uniform1f(at[name], value);
  gl.uniform1fv(at.P, past);
  gl.uniform1i(at.K, shape);
  gl.uniform3fv(at.A, look.light);
  gl.uniform3fv(at.B, look.shade);
  gl.drawArrays(gl.POINTS, 0, count);
  if (goes && !calm.matches || Math.abs(off.size) + Math.abs(off.x) + Math.abs(off.y) > .1 || look.near > .01 && look.near < .99) frame = requestAnimationFrame(draw); else last = 0;
}

/** Something happened: it moves again, or shows what has changed. */
export function wake() {
  awake = performance.now();
  if (want.on && spot && !frame && (gl || build())) { last = 0; frame = requestAnimationFrame(draw); }
}
export function begin(where, place) {
  canvas = where;
  spot = place;
  [night, calm].forEach(query => query.addEventListener("change", wake));
  canvas.addEventListener("webglcontextlost", event => { event.preventDefault(); cancelAnimationFrame(frame); frame = 0; gl = null; });  // (macOS may take the graphics away and give them back)
  canvas.addEventListener("webglcontextrestored", wake);
  wake();
}
/** What it is to be: shape, color, motion, listening, busy, on (is the window on the screen?). */
export function be(what) {
  if (what.on === false && want.on) { cancelAnimationFrame(frame); frame = 0; look.gone = 1; shown = null; }  // the next time it gathers from its dots again
  if (Object.entries(what).some(([name, value]) => want[name] !== value)) { Object.assign(want, what); wake(); }
}
export function hear(voice) { loud = Math.min(1, Math.max(0, voice)); heardAt = performance.now(); if (!frame) wake(); }
/** Show how strongly it moves, with a pretended voice. */
export function pretend() { demo = performance.now() + 5700; wake(); }

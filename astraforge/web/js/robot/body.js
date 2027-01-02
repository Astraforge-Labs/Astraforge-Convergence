// SPDX-License-Identifier: AGPL-3.0-only
// How the robot moves: what it does in each mood, how it wakes up with its boosters, and how it folds up to sleep.
import {build, HIP, SOLE, stage} from "./parts.js";
import {canvas as screen, paint} from "./screen.js";

const {sin, cos, PI, min, max, abs, floor} = Math;
const clamp = (v, a = 0, b = 1) => max(a, min(b, v)),
  mix = (a, b, k) => a + (b - a) * k,
  ease = k => clamp(k) ** 2 * (3 - 2 * clamp(k)),
  /** 0 before the second `a`, 1 after `b`, and smooth in between. */
  from = (t, a, b) => ease((t - a) / (b - a));

// -- moods --------------------------------------------------------------------------------
const STAND = 0.86, // from the sole to the hip, on its feet
  PACKED = 0.475,
  GROUND = PACKED + SOLE; // the middle of the body when it lies on the floor
const REST = {high: STAND, lean: 0, tilt: 0, turn: 0, droop: 0, left: 0, right: 0},
  SPRING = {
    high: [190, 15],
    lean: [120, 15],
    tilt: [130, 14],
    turn: [70, 14],
    droop: [110, 7],
    left: [420, 34],
    right: [420, 34],
  }; // how stiff, and how fast it comes to rest
const face = (eyes, mouth, more) => ({eyes, mouth, ...more}),
  LOOKS = face("open", "smile");
/** Small things that it does by itself while it waits for work. */
const PLAY = [
  t => [{tilt: 0.09, left: 0.1 * max(0, sin(t * 9))}, face("wink", "smile")],
  t => [{turn: 0.5 * sin(t * 2), lean: 0.03}, face("open", "round", {x: 0.8 * sin(t * 2)})],
  t => [
    {
      high: STAND - 0.05 - 0.05 * abs(sin(t * 8)),
      tilt: 0.1 * sin(t * 8),
      left: 0.14 * max(0, sin(t * 8)),
      right: 0.14 * max(0, -sin(t * 8)),
    },
    face("joy", "laugh"),
  ],
  () => [{tilt: -0.05}, face("open", "cat", {text: "HELLO!"})],
];
const PLAYS = 4; // seconds
/** What it does in each mood, `t` seconds after it began: the pose, and what the screen shows. */
const MOODS = {
  ready: () => [{}, LOOKS],
  listening: (t, typed) => [
    {lean: 0.13, high: STAND - 0.07, tilt: 0.05},
    face("open", "round", {
      x: typed ? clamp(typed.length / 30 - 0.7, -0.9, 0.9) : 0,
      y: 0.5,
      text: typed.slice(-15).toUpperCase(),
    }),
  ],
  thinking: t => [
    {lean: -0.06, tilt: 0.05 * sin(t * 2.2), turn: 0.18 * sin(t * 1.1), right: 0.11 * max(0, sin(t * 8))},
    face("open", t % 3 < 1.5 ? "flat" : "wave", {x: 0.7 * sin(t * 1.3), y: -0.55, text: "THINKING"}),
  ],
  waiting: t => [
    {high: STAND - 0.03 + 0.03 * sin(t * 6), tilt: -0.06, left: 0.09 * max(0, sin(t * 6))},
    face("hope", "smile", {text: "YOUR YES?"}),
  ],
  done: t => [{}, t < 1.25 ? {sign: "tick", age: t} : face("joy", "laugh")],
  lost: t => [
    {high: STAND - 0.13, lean: 0.09, droop: 0.95, tilt: 0.05 * sin(t)},
    face("sad", "sad", {text: "NO ANSWER", cold: true, sign: "noise"}),
  ],
};
/** What it does when somebody clicks it. */
const TOUCH = {
  love: [2.2, t => [{tilt: 0.1 * sin(t * 8), high: STAND - 0.06 * abs(sin(t * 8))}, face("heart", "laugh")]],
  dizzy: [2.6, t => [{tilt: 0.2 * sin(t * 5), lean: 0.1 * cos(t * 5)}, face("dizzy", "wave")]],
};

// -- waking up and folding up -----------------------------------------------------------------
const LIFTS = 2.95,
  TURNS = 3.7,
  LANDS = 4.45,
  AWAKE = 6.5,
  FOLDS = 3.4, // seconds
  TOP = 2.35;
const ON = {plug: 0, cord: 0, flat: 0, shake: 0, fire: 0, out: 0, shut: 0, inside: 0, packed: 0, flip: 0, on: 1};
/** It is plugged in, counts down, jumps up on its boosters, turns over in the air, and lands on its feet. */
function waking(t) {
  const off = from(t, 2.25, 2.85),
    part = {
      ...ON,
      plug: from(t, 0, 0.8) * (1 - off),
      cord: 1 - off,
      flat: 1 - from(t, 2.2, 2.7),
      on: from(t, 0.9, 1.2),
    };
  if (t > LANDS)
    return {...part, show: t < LANDS + 0.5 ? face("wide", "round") : face("star", "laugh", {text: "READY!"})};
  const third = (LIFTS - 2.1) / 3,
    count = clamp((t - 2.1) / third, 0, 2.99);
  return {
    ...part,
    shake: (t > 0.78 && t < 0.95) || (t > 2.5 && t < LIFTS) ? 0.014 : 0,
    fire: t < 2.5 ? 0 : t < 3.35 ? from(t, 2.5, LIFTS) : t < 3.95 ? 0.3 : 0.85,
    out: from(t, 2.3, 2.6),
    shut: 1 - from(t, 3.05, 3.25),
    inside: 1 - from(t, 3.2, 3.5),
    packed: 1 - from(t, 3.45, 3.95),
    flip: -2 * PI * from(t, 3.12, 4.18),
    high: STAND,
    y:
      t < LIFTS
        ? GROUND + 0.03 * from(t, 2.5, LIFTS)
        : t < TURNS
          ? mix(GROUND + 0.03, TOP, 1 - (1 - (t - LIFTS) / (TURNS - LIFTS)) ** 2)
          : mix(TOP, STAND + SOLE, ((t - TURNS) / (LANDS - TURNS)) ** 1.9),
    show:
      t < 2.1
        ? {sign: "connecting", part: clamp((t - 1.05) / 0.95)}
        : t < LIFTS
          ? {sign: "count", count: 3 - floor(count), part: count % 1}
          : t < 4.2
            ? face("tight", "laugh")
            : face("wide", "round"),
  };
}
/** Down to the floor, the legs fold and go into the sides, the doors close, and the screen goes off. `k` goes from 0 to 1. */
function folding(k) {
  const high = mix(STAND, PACKED, from(k, 0, 0.34));
  return {
    ...ON,
    high,
    y: high + SOLE,
    packed: from(k, 0.34, 0.58),
    inside: from(k, 0.58, 0.76),
    flat: from(k, 0.62, 0.85),
    shut: from(k, 0.76, 0.92),
    on: 1 - from(k, 0.84, 0.98),
    show: k < 0.45 ? face("closed", "round") : face("closed", "flat", {text: "GOOD NIGHT"}),
  };
}
const JUMPS = 0.85; // seconds of the small jump when something is done

// -- the robot ----------------------------------------------------------------------------------
const CALM = 25, // seconds without anything new, then it stands still and costs nothing
  PAUSE = 20;
export class Robot {
  constructor() {
    this.canvas = document.createElement("canvas");
    this.canvas.setAttribute("aria-hidden", "true");
    this.view = stage(this.canvas);
    this.parts = build();
    this.parts.all.rotation.y = -0.3;
    this.view.scene.add(this.parts.all);
    this.quiet = matchMedia("(prefers-reduced-motion: reduce)");
    this.slow = false; // a computer without a graphics chip gets a picture that stands still
    this.pose = {...REST};
    this.speed = Object.fromEntries(Object.keys(REST).map(k => [k, 0]));
    Object.assign(this, {mood: "ready", t: 0, typed: "", touch: null, pokes: 0, fresh: 0, fire: 0, light: 0, clock: 0});
    [this.look, this.mouse, this.turned, this.move] = [[0, 0], [0, 0], 0, null];
    this.size = new ResizeObserver(() => this.fit());
    this.seen = new IntersectionObserver(([entry]) => {
      this.shown = entry.isIntersecting;
      this.wake();
    });
    this.quiet.addEventListener("change", () => this.wake());
    document.addEventListener("visibilitychange", () => this.wake());
    this.listen();
  }
  get still() {
    return this.slow || this.quiet.matches;
  }
  /** Stands in the element from now on. */
  enter(element, mood) {
    if (this.canvas.parentElement !== element) {
      this.size.disconnect();
      this.seen.disconnect();
      element.prepend(this.canvas);
      this.size.observe(element);
      this.seen.observe(element);
      this.eye = null;
    }
    if (mood !== this.mood || mood === "waking") this.feel(mood);
    this.wake();
  }
  feel(mood) {
    if (mood === "waking" && this.still) mood = "ready";
    if (this.mood === "waking" && mood !== "asleep" && this.t < AWAKE) return void (this.then = mood); // let it land first
    if (mood === "folding" && this.still) mood = "asleep";
    [this.mood, this.t, this.touch, this.then] = [mood, 0, null, null];
    if (mood === "asleep") this.pose.high = PACKED;
    this.wake();
  }
  /** The words in the box while somebody writes. */
  hears(text) {
    if (!["ready", "listening"].includes(this.mood) || text === this.typed) return;
    this.typed = text;
    this.speed.high -= 0.35;
    if (this.mood !== (text ? "listening" : "ready")) this.feel(text ? "listening" : "ready");
    this.wake();
  }
  listen() {
    let from = null;
    const c = this.canvas;
    addEventListener(
      "pointermove",
      e => {
        if (this.still || !this.shown || this.mood !== "ready") return;
        const r = c.getBoundingClientRect();
        this.mouse = [
          clamp((e.clientX - r.left - r.width / 2) / 420, -1, 1),
          clamp((e.clientY - r.top - r.height * 0.45) / 300, -1, 1),
        ];
        this.wake();
      },
      {passive: true},
    );
    c.addEventListener("pointerdown", e => {
      from = {x: e.clientX, far: 0};
      c.setPointerCapture(e.pointerId);
    });
    c.addEventListener("pointermove", e => {
      if (!from) return;
      const way = e.clientX - from.x;
      from = {x: e.clientX, far: from.far + abs(way)};
      this.turned += way * 0.011;
      this.wake();
    });
    c.addEventListener("pointerup", () => {
      if (from?.far < 5 && this.mood === "ready" && this.touch?.name !== "dizzy") {
        this.pokes = this.touch ? this.pokes + 1 : 1;
        this.touch = {name: this.pokes > 3 ? "dizzy" : "love", t: 0};
        if (this.pokes > 3) this.pokes = 0;
      }
      from = null;
      this.wake();
    });
  }
  // -- time ----------------------------------------------------------------------------------
  /** Something new: it moves for a while. */
  wake() {
    this.fresh = 0;
    clearTimeout(this.nap);
    if (!this.shown || document.hidden) return this.stop();
    if (this.still) {
      this.stop();
      return this.settle();
    }
    if (!this.frame) {
      this.last = 0;
      this.frame = requestAnimationFrame(now => this.tick(now));
    }
  }
  stop() {
    cancelAnimationFrame(this.frame);
    this.frame = 0;
  }
  tick(now) {
    const seconds = this.last ? (now - this.last) / 1000 : 0,
      lazy = this.mood === "asleep" ? 0.07 : 0; // asleep, a few pictures each second are enough
    this.frame = requestAnimationFrame(next => this.tick(next));
    if (seconds && seconds < lazy) return;
    this.last = now;
    if (!lazy && this.tooSlow(seconds)) return this.wake();
    this.step(min(0.05, seconds));
    this.fresh += seconds;
    if (this.fresh > CALM && ["ready", "asleep", "lost", "waiting"].includes(this.mood) && !this.move) {
      this.stop();
      if (this.mood === "ready")
        this.nap = setTimeout(() => {
          this.wake();
          this.fresh = CALM - PLAYS - 1;
          this.move = {play: PLAY[floor(Math.random() * PLAY.length)], t: 0};
        }, PAUSE * 1000);
    }
  }
  tooSlow(seconds) {
    if (this.checked || !seconds) return false;
    this.times = [...(this.times || []), seconds];
    if (this.times.length < 30) return false;
    this.checked = true;
    this.slow = this.times.slice(5).reduce((a, b) => a + b) / 25 > 0.09;
    if (this.slow) Object.assign(this, {mood: this.then || (this.mood === "waking" ? "ready" : this.mood), t: 0});
    return this.slow;
  }
  /** One picture for those who want no movement, or whose computer is too slow for it. */
  settle() {
    if (this.mood === "folding") this.mood = "asleep";
    if (this.mood === "waking") this.mood = "ready";
    this.t = this.mood === "done" ? 0.6 : 0.3;
    this.pose = {...REST, ...(this.mood === "asleep" ? {high: PACKED} : this.now()[0])};
    for (const k in this.speed) this.speed[k] = 0;
    this.light = this.mood === "asleep" ? 0 : 1;
    this.eye = null;
    this.step(0);
  }
  now() {
    if (this.touch) return TOUCH[this.touch.name][1](this.touch.t);
    if (this.move && this.mood === "ready") return this.move.play(this.move.t);
    return MOODS[this.mood](this.t, this.typed);
  }
  step(seconds) {
    const before = this.t,
      t = (this.t += seconds);
    this.clock += seconds;
    if (this.touch && (this.touch.t += seconds) > TOUCH[this.touch.name][0]) this.touch = null;
    if (this.move && (this.move.t += seconds) > PLAYS) this.move = null;
    if (this.mood === "waking" && t > AWAKE) return this.feel(this.then || "ready");
    if (this.mood === "folding" && t > FOLDS) return this.feel("asleep");
    const {smoke} = this.parts;
    let part = {...ON},
      pose = {};
    if (this.mood === "waking") {
      part = waking(t);
      if (t > 2.5 && t < 3.35 && Math.random() < seconds * 34) smoke.puff(1, 1.1);
      if (before < LANDS && t >= LANDS) {
        smoke.puff(16, 1.5);
        this.speed.high = -4.2;
      }
    } else if (this.mood === "folding") part = folding(t / FOLDS);
    else if (this.mood === "asleep") part = {...folding(1), on: 0, show: {}};
    else [pose, part.show] = this.now();
    this.spring({...REST, ...pose}, part.high, seconds);
    this.place(part, seconds, before);
    smoke.move(seconds);
    this.shine(part, seconds);
    this.view.renderer.render(this.view.scene, this.view.camera);
  }
  spring(want, fixed, seconds) {
    if (fixed !== undefined) {
      this.pose.high = fixed;
      this.speed.high = 0;
    }
    const parts = Math.ceil(seconds / 0.008);
    for (let i = 0; i < parts; i++)
      for (const k in REST) {
        if (k === "high" && fixed !== undefined) continue;
        const [stiff, rest] = SPRING[k];
        this.speed[k] += (((want[k] - this.pose[k]) * stiff - this.speed[k] * rest) * seconds) / parts;
        this.pose[k] += (this.speed[k] * seconds) / parts;
      }
  }
  place(part, seconds, before) {
    const {rig, body, stick, legs, shut, fire, cord, all, high: tall} = this.parts,
      {pose, t} = this,
      free = part.high === undefined ? 1 : 0; // it stands by itself
    let y = part.y ?? pose.high + SOLE,
      high = pose.high,
      spin = 0,
      heat = part.fire;
    if (this.mood === "done" && t > 0.1 && t < 0.1 + JUMPS) {
      const k = (t - 0.1) / JUMPS;
      y = STAND + SOLE + 2 * k * (1 - k);
      high = STAND - 0.1 * sin(k * PI);
      spin = 2 * PI * ease(k);
      heat = k < 0.25 ? 0.8 : k > 0.78 ? 0.5 : 0.15;
      if (before <= 0.1) this.parts.smoke.puff(6, 1.1);
      if (k > 0.96) this.speed.high = -2.2;
    }
    const shake = () => part.shake * (Math.random() - 0.5);
    rig.position.set(2 * shake(), y + shake(), 0);
    rig.rotation.set(part.flip, spin + pose.turn, 0);
    all.rotation.y = -0.3 + this.turned;
    body.rotation.set(free * (pose.lean + 0.012 * sin(this.clock * 1.8)), this.look[0] * 0.22, free * pose.tilt);
    stick.rotation.z =
      -1.5 * part.flat - pose.droop + (1 - part.flat) * (0.07 * sin(this.clock * 2.6) - this.speed.tilt * 0.05);
    shut(part.shut);
    legs.forEach((leg, i) =>
      leg({
        high: high - pose[i ? "right" : "left"],
        packed: part.packed,
        inside: part.inside,
        hangs: y > STAND + SOLE + 0.05,
      }),
    );
    this.fire += (heat - this.fire) * min(1, seconds * 16);
    fire(this.fire, part.flip < -0.4 ? 2 : max(0.03, (y - 0.5) * 1.05), max(part.out, min(1, this.fire * 3)));
    cord(part.cord > 0.02, part.plug, y - 0.35);
    this.follow(y, seconds, tall);
  }
  /** The camera goes up with it, and comes closer when it lies on the floor. */
  follow(y, seconds) {
    const {camera} = this.view,
      air = clamp((y - STAND - SOLE) / 1.4),
      near = this.mood === "asleep" ? 1 : this.mood === "folding" ? from(this.t, 1.2, 3.2) : 0,
      high = 2.45 - 0.6 * near + air * 1.5,
      wide = 2.6 - 0.5 * near,
      want = [max(high, wide / camera.aspect) / 2 / Math.tan((camera.fov * PI) / 360), 0.97 - 0.3 * near + air * 0.75];
    this.eye = this.eye?.map((v, i) => v + (want[i] - v) * min(1, seconds * 7)) || want;
    const [far, at] = this.eye;
    camera.position.set(0, at + far * 0.11, far + 0.4);
    camera.lookAt(0, at, 0);
  }
  /** The lamp, the small light, and the screen. */
  shine(part, seconds) {
    const {glow, starGlow, standby, picture} = this.parts,
      {t, clock} = this;
    const want = {asleep: 0, folding: 1 - from(t, 2.6, 3.2), waking: from(t, 1.1, 2.4), lost: 0.25}[this.mood] ?? 1;
    this.light += (want - this.light) * min(1, seconds * 6);
    glow.lamp.color.lerpColors(glow.COLD, glow.WARM, this.light);
    starGlow.material.opacity = 0.7 * this.light;
    if (this.light < 0.5) standby.color.setRGB(0.5 + 0.9 * max(0, sin(clock * 2)), 0.06, 0.08);
    else standby.color.setRGB(0.15, 0.9, 0.08);
    const looks = this.mood === "ready" && !this.touch && !this.move;
    this.look = this.look.map((v, i) => v + ((looks ? this.mouse[i] : 0) - v) * min(1, seconds * 7));
    const beat = clock % 4.1,
      open = beat > 3.95 || (clock % 12.3 > 11.95 && beat > 3.7 && beat < 3.82) ? 0.05 : 1;
    paint(clock, {x: this.look[0], y: this.look[1], open, on: part.on, ...part.show});
    picture.needsUpdate = true;
  }
  fit() {
    const {clientWidth: w, clientHeight: h} = this.canvas.parentElement || {};
    if (!w || !h) return;
    const {renderer, camera} = this.view;
    renderer.setPixelRatio(min(2, devicePixelRatio));
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    if (this.still) this.settle();
    else this.step(0);
  }
}
export {screen};

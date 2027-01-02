// SPDX-License-Identifier: AGPL-3.0-only
// What the screen of the robot can show: eyes, mouths, signs and words, all drawn in light.
const W = 640,
  H = 476,
  {sin, cos, PI, min, abs} = Math;
const AMBER = "#ffbe63",
  GOLD = "#ffd25e",
  PINK = "#ff5f78",
  GREEN = "#86e694",
  BLUE = "#8fb6ff";
const FONT = '"JetBrains Mono", "Cascadia Code", Consolas, monospace';
export const canvas = document.createElement("canvas");
canvas.width = W;
canvas.height = H;
const g = canvas.getContext("2d");
/** The fine dark lines of an old television. */
const lines = document.createElement("canvas");
lines.width = W;
lines.height = H;
{
  const c = lines.getContext("2d");
  c.fillStyle = "rgba(0,0,0,.2)";
  for (let y = 0; y < H; y += 5) c.fillRect(0, y, W, 2);
}

function light(color, blur = 22) {
  g.fillStyle = g.strokeStyle = g.shadowColor = color;
  g.shadowBlur = blur;
  g.lineCap = g.lineJoin = "round";
}
function at(x, y, size, draw) {
  g.save();
  g.translate(x, y);
  g.scale(size, size);
  draw();
  g.restore();
}
function stroke(width, ...points) {
  g.lineWidth = width;
  g.beginPath();
  points.forEach(([x, y], i) => g[i ? "lineTo" : "moveTo"](x, y));
  g.stroke();
}
/** A part of a circle. The angles count in half turns. */
function arc(width, x, y, r, from, to) {
  g.lineWidth = width;
  g.beginPath();
  g.arc(x, y, r, from * PI, to * PI);
  g.stroke();
}
function oval(x, y, w, h, turn = 0) {
  g.beginPath();
  g.ellipse(x, y, w, h, turn, 0, 7);
  g.fill();
}
function heart() {
  g.beginPath();
  g.moveTo(0, 46);
  g.bezierCurveTo(-74, -4, -50, -58, -20, -50);
  g.bezierCurveTo(-8, -47, -2, -38, 0, -28);
  g.bezierCurveTo(2, -38, 8, -47, 20, -50);
  g.bezierCurveTo(50, -58, 74, -4, 0, 46);
  g.fill();
}
function star(r) {
  g.beginPath();
  for (let i = 0; i < 10; i++) {
    const a = (i * PI) / 5 - PI / 2,
      q = i % 2 ? r * 0.45 : r;
    g.lineTo(cos(a) * q, sin(a) * q);
  }
  g.closePath();
  g.fill();
}
function eye(open) {
  oval(0, 0, 33, 46 * open);
  g.shadowBlur = 0;
  g.fillStyle = "#fff3d8";
  oval(0, -5, 15, 22 * open);
}
/** Each eye by its name. `side` is -1 for the left one and 1 for the right one. */
const EYES = {
  open(side, t, open) {
    light(AMBER);
    if (open < 0.2) stroke(13, [-30, 0], [30, 0]);
    else eye(open);
  },
  wide() {
    light(AMBER);
    eye(1.28);
  },
  joy() {
    light(AMBER);
    arc(14, 0, 20, 36, 1.12, 1.88);
  },
  closed() {
    light(AMBER, 14);
    arc(12, 0, -14, 32, 0.15, 0.85);
  },
  tight(side) {
    light(AMBER);
    stroke(14, [side * 26, -26], [side * -18, 0], [side * 26, 26]);
  },
  heart(side, t) {
    light(PINK, 30);
    const beat = 1 + 0.12 * sin(t * 9);
    g.scale(beat, beat);
    heart();
    g.shadowBlur = 0;
    g.fillStyle = "rgba(255,255,255,.55)";
    oval(-22, -27, 11, 7, -0.6);
  },
  star(side, t) {
    light(GOLD, 30);
    g.rotate(side * 0.25 * sin(t * 5));
    star(56 + 4 * sin(t * 11));
  },
  wink(side, t) {
    if (side > 0) EYES.joy();
    else EYES.open(side, t, 1);
  },
  dizzy(side, t) {
    light(AMBER);
    g.rotate(side * t * 7);
    g.lineWidth = 9;
    g.beginPath();
    for (let a = 0; a < 15; a += 0.25) g.lineTo(cos(a) * a * 2.9, sin(a) * a * 2.9);
    g.stroke();
  },
  sad(side) {
    light(BLUE);
    eye(0.85);
    light(BLUE, 12);
    stroke(9, [side * 30, -52], [side * -26, -66]);
  },
  hope(side) {
    light(AMBER);
    eye(1.12);
    light(AMBER, 12);
    stroke(9, [-26, -70 - 4 * side], [26, -70 + 4 * side]);
  },
};
const MOUTHS = {
  smile: () => arc(11, 0, -16, 32, 0.18, 0.82),
  flat: () => stroke(11, [-20, 4], [20, 4]),
  sad: () => arc(11, 0, 30, 28, 1.2, 1.8),
  round() {
    g.lineWidth = 10;
    g.beginPath();
    g.ellipse(0, 4, 13, 17, 0, 0, 7);
    g.stroke();
  },
  laugh() {
    g.beginPath();
    g.moveTo(-36, -12);
    g.quadraticCurveTo(0, -4, 36, -12);
    g.quadraticCurveTo(30, 34, 0, 34);
    g.quadraticCurveTo(-30, 34, -36, -12);
    g.fill();
    g.shadowBlur = 0;
    g.fillStyle = PINK;
    oval(0, 24, 17, 8);
  },
  cat() {
    arc(9, -14, -4, 14, 0.05, 0.95);
    arc(9, 14, -4, 14, 0.05, 0.95);
  },
  wave(t) {
    g.lineWidth = 10;
    g.beginPath();
    for (let x = -30; x <= 30; x += 4) g.lineTo(x, 4 + 6 * sin(x * 0.22 + t * 8));
    g.stroke();
  },
};
function words(text, y, size, color = AMBER) {
  light(color, 16);
  g.textAlign = "center";
  g.textBaseline = "middle";
  do g.font = `800 ${size}px ${FONT}`;
  while (g.measureText(text).width > W - 96 && (size -= 2) > 18);
  g.fillText(text, W / 2, y);
}
/** Signs that stand in place of the face, or behind it. */
const SIGNS = {
  count(t, {count, part}) {
    words(String(count), H / 2 + 16, 290);
    light(AMBER, 12);
    arc(12, W / 2, H / 2, 186, -0.5, 1.5 - 2 * part);
  },
  connecting(t, {part}) {
    at(W / 2, 170, 1.25, () => {
      light(AMBER);
      g.rotate(t * 2.4);
      star(46 + 5 * sin(t * 8));
    });
    words("CONNECTING", 300, 66);
    light(AMBER, 10);
    g.lineWidth = 5;
    g.strokeRect(120, 352, 400, 34);
    g.fillRect(128, 360, 384 * part, 18);
  },
  tick(t, {age}) {
    const first = min(1, age / 0.15),
      second = min(1, Math.max(0, age / 0.15 - 1));
    light(GREEN, 32);
    at(W / 2, H / 2 - 30, 1.7 + 0.2 * (first + second), () =>
      stroke(
        20,
        [-52, 4],
        [-52 + 36 * first, 4 + 38 * first],
        [-52 + 36 * first + 74 * second, 42 * first - 90 * second + 4 * (1 - first)],
      ),
    );
    words("DONE", 396, 78, GREEN);
  },
  noise(t) {
    for (let i = 0; i < 420; i++) {
      const v = Math.random();
      g.fillStyle = `rgba(190,205,235,${v * 0.34})`;
      g.fillRect(Math.random() * W, Math.random() * H, 6 + v * 26, 4);
    }
    g.fillStyle = "rgba(190,210,255,.12)";
    g.fillRect(0, ((t * 190) % (H + 120)) - 60, W, 44);
  },
};
function asleep(t) {
  for (const i of [0, 1, 2]) {
    const k = (t / 3.6 + i / 3) % 1;
    g.globalAlpha = sin(k * PI) * 0.5;
    light(AMBER, 10);
    g.textAlign = "center";
    g.font = `800 ${34 + k * 46}px ${FONT}`;
    g.fillText("z", W / 2 - 50 + k * 120 + 12 * sin(k * 9), H * 0.68 - k * 190);
  }
  g.globalAlpha = 1;
}
/**
 * Draws one picture. `on` goes from 0 to 1 while the screen comes on, `x` and `y` say where it looks, and `open` how far
 * the eyes are open.
 */
export function paint(t, {on, eyes, mouth = "smile", x = 0, y = 0, open = 1, text, sign, cold, listens, ...more}) {
  g.setTransform(1, 0, 0, 1, 0, 0);
  g.shadowBlur = 0;
  g.fillStyle = "#04060b";
  g.fillRect(0, 0, W, H);
  if (on < 0.02) return asleep(t);
  g.save(); // an old television comes on as a line that opens, and goes off the same way
  g.translate(W / 2, H / 2);
  g.scale(min(1, on * 4), on < 0.25 ? 0.012 : (on - 0.25) / 0.75);
  g.translate(-W / 2, -H / 2);
  const glow = g.createRadialGradient(W / 2, H / 2, 20, W / 2, H / 2, 380);
  glow.addColorStop(0, cold ? "rgba(90,130,230,.16)" : "rgba(255,150,50,.13)");
  glow.addColorStop(1, "rgba(0,0,0,0)");
  g.fillStyle = glow;
  g.fillRect(0, 0, W, H);
  if (on < 0.6) {
    g.globalAlpha = 1 - on / 0.6;
    g.fillStyle = "#fff4de";
    g.fillRect(0, 0, W, H);
    g.globalAlpha = 1;
  }
  if (sign) SIGNS[sign](t, more);
  if (eyes) {
    const size = text ? 1.06 : 1.39,
      cx = W / 2 + x * 62,
      cy = (text ? 158 : 196) + y * 40;
    for (const side of [-1, 1]) at(cx + side * 93 * size, cy, size, () => EYES[eyes](side, t, open));
    at(cx + x * 10, cy + 82 * size, size, () => {
      light(cold ? BLUE : AMBER);
      MOUTHS[mouth](t);
    });
  }
  if (text) words(text, H - 96, 76, cold ? BLUE : AMBER);
  if (listens) {
    light(AMBER, 10);
    for (let i = 0; i < 9; i++) {
      const high = 8 + 26 * abs(sin(t * 7 + i * 1.3));
      g.fillRect(W / 2 - 104 + i * 24, H - 52 - high / 2, 12, high);
    }
  }
  g.restore();
  g.shadowBlur = 0;
  g.drawImage(lines, 0, 0);
}

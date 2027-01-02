// SPDX-License-Identifier: AGPL-3.0-only
// The parts of the robot: painted metal, joints, legs and boosters. All of it is built here, no model file is loaded.
import * as three from "../../vendor/three-0.188.0.js";
import {canvas as screen} from "./screen.js";

const {sin, cos, PI, max, hypot} = Math,
  side = PI / 2;
/** Chance that is the same every time, so the robot always has the same scratches. */
let seed = 7;
const chance = () => (seed = (seed * 16807) % 2147483647) / 2147483647;

export function drawn(width, height, draw) {
  const canvas = document.createElement("canvas");
  [canvas.width, canvas.height] = [width, height];
  draw(canvas.getContext("2d"), width, height);
  return new three.CanvasTexture(canvas);
}
function repeating(texture) {
  texture.wrapS = texture.wrapT = three.RepeatWrapping;
  return texture;
}
/** Paint with clouds, scratches and chips. */
function worn(color, wear) {
  const texture = drawn(512, 512, (g, w) => {
    g.fillStyle = color;
    g.fillRect(0, 0, w, w);
    for (let i = 0; i < 900; i++) {
      g.fillStyle = `rgba(${chance() > 0.5 ? "255,255,255" : "0,0,0"},${chance() * 0.045})`;
      const size = 8 + chance() * 60;
      g.beginPath();
      g.ellipse(chance() * w, chance() * w, size, size * 0.4, chance() * 3, 0, 7);
      g.fill();
    }
    for (let i = 0; i < 70 * wear; i++) {
      const [x, y, turn, long] = [chance() * w, chance() * w, chance() * 7, 5 + chance() * 34];
      g.strokeStyle = `rgba(215,222,235,${0.12 + chance() * 0.4})`;
      g.lineWidth = 0.5 + chance() * 1.1;
      g.beginPath();
      g.moveTo(x, y);
      g.lineTo(x + cos(turn) * long, y + sin(turn) * long);
      g.stroke();
    }
    g.fillStyle = "rgba(38,42,52,.75)";
    for (let i = 0; i < 34 * wear; i++) {
      const [x, y, size] = [chance() * w, chance() * w, 1.5 + chance() * 5];
      g.beginPath();
      for (let k = 0; k < 7; k++) g.lineTo(x + cos(k) * size * (0.5 + chance()), y + sin(k) * size * (0.5 + chance()));
      g.fill();
    }
  });
  texture.colorSpace = three.SRGBColorSpace;
  return repeating(texture);
}
const grain = repeating(
  drawn(256, 256, (g, w) => {
    g.fillStyle = "#999";
    g.fillRect(0, 0, w, w);
    for (let i = 0; i < 2600; i++) {
      const v = Math.floor(90 + chance() * 150);
      g.fillStyle = `rgba(${v},${v},${v},.3)`;
      g.fillRect(chance() * w, chance() * w, 2 + chance() * 20, 1 + chance() * 1.5);
    }
  }),
);
const paint = (color, wear) =>
  new three.MeshPhysicalMaterial({
    map: worn(color, wear),
    roughness: 0.62,
    roughnessMap: grain,
    bumpMap: grain,
    bumpScale: 0.25,
    metalness: 0.25,
    clearcoat: 0.35,
    clearcoatRoughness: 0.4,
  });
const metal = (color, roughness) =>
  new three.MeshStandardMaterial({color, roughness, roughnessMap: grain, metalness: 0.95});
const M = {
  orange: paint("#d8761f", 1.3),
  graphite: paint("#3c424f", 1.2),
  steel: metal(0xa9b3c6, 0.55),
  dark: metal(0x343a47, 0.75),
  brass: metal(0xe09a45, 0.5),
  rubber: new three.MeshStandardMaterial({color: 0x15171c, roughness: 0.92}),
};
const WARM = new three.Color(1.9, 0.78, 0.14),
  COLD = new three.Color(0.07, 0.08, 0.11);
const lamp = new three.MeshBasicMaterial({color: COLD.clone()});

// -- shapes -----------------------------------------------------------------------------
/** Puts a shape into a group. `turn` holds the angles around x, y and z. */
function add(parent, shape, material, [x, y, z] = [0, 0, 0], turn = [0, 0, 0]) {
  const mesh = new three.Mesh(shape, material);
  mesh.position.set(x, y, z);
  mesh.rotation.set(...turn);
  mesh.castShadow = mesh.receiveShadow = true;
  parent.add(mesh);
  return mesh;
}
function group(parent, x = 0, y = 0, z = 0) {
  const made = new three.Group();
  made.position.set(x, y, z);
  parent?.add(made);
  return made;
}
const box = (w, h, d, round = 0.04) => new three.RoundedBoxGeometry(w, h, d, 4, round),
  rod = (top, bottom, high, parts = 32) => new three.CylinderGeometry(top, bottom, high, parts),
  ball = (r, parts = 28) => new three.SphereGeometry(r, parts, Math.floor(parts * 0.7)),
  ring = (r, thick, parts = 40) => new three.TorusGeometry(r, thick, 10, parts);
export function pipe(points, r, {closed = false, parts = 40} = {}) {
  const way = new three.CatmullRomCurve3(
    points.map(p => new three.Vector3(...p)),
    closed,
  );
  return new three.TubeGeometry(way, parts, r, 8, closed);
}
const ALONG_X = [0, 0, side],
  ALONG_Z = [side, 0, 0];

/** A joint: a drum along x with a brass cap and a bolt on both ends. */
function joint(parent, r, wide) {
  add(parent, rod(r, r, wide), M.dark, [0, 0, 0], ALONG_X);
  for (const s of [-1, 1]) {
    add(parent, rod(r * 0.78, r * 0.86, 0.03), M.brass, [s * (wide / 2 + 0.012), 0, 0], ALONG_X);
    add(parent, rod(r * 0.28, r * 0.28, 0.03, 6), M.dark, [s * (wide / 2 + 0.035), 0, 0], ALONG_X);
  }
}
function piston(parent, from, to) {
  const a = new three.Vector3(...from),
    way = new three.Vector3(...to).sub(a),
    turn = new three.Quaternion().setFromUnitVectors(new three.Vector3(0, 1, 0), way.clone().normalize());
  for (const [r, middle, part, material] of [
    [0.034, 0.3, 0.58, M.dark],
    [0.019, 0.7, 0.62, M.steel],
  ]) {
    const mesh = add(parent, rod(r, r, way.length() * part, 14), material);
    mesh.position.copy(a).addScaledVector(way, middle);
    mesh.quaternion.copy(turn);
  }
}
const haloTexture = drawn(128, 128, g => {
  const light = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  light.addColorStop(0, "rgba(255,170,70,.9)");
  light.addColorStop(0.35, "rgba(255,140,40,.28)");
  light.addColorStop(1, "rgba(255,120,20,0)");
  g.fillStyle = light;
  g.fillRect(0, 0, 128, 128);
});
function halo(parent, size, [x, y, z]) {
  const sprite = new three.Sprite(
    new three.SpriteMaterial({map: haloTexture, blending: three.AdditiveBlending, depthWrite: false, opacity: 0}),
  );
  sprite.scale.setScalar(size);
  sprite.position.set(x, y, z);
  parent.add(sprite);
  return sprite;
}

// -- the body ---------------------------------------------------------------------------
const WIDE = 1.16,
  HIGH = 0.92,
  DEEP = 0.7,
  FRONT = DEEP / 2,
  GLASS = [0.9, HIGH - 0.25];
/** The points of a rectangle with round corners. */
function frame(w, h, r, z = 0) {
  return [
    [1, 1],
    [-1, 1],
    [-1, -1],
    [1, -1],
  ].flatMap(([x, y], corner) =>
    Array.from({length: 7}, (_, i) => {
      const a = (corner + i / 6) * side;
      return [x * (w / 2 - r) + cos(a) * r, y * (h / 2 - r) + sin(a) * r, z];
    }),
  );
}
function glass() {
  const [w, h] = GLASS,
    shape = new three.PlaneGeometry(w, h, 30, 20),
    at = shape.attributes.position;
  for (let i = 0; i < at.count; i++)
    at.setZ(i, 0.028 * (1 - ((at.getX(i) / w) * 2) ** 2) * (1 - ((at.getY(i) / h) * 2) ** 2)); // slightly round, like an old tube
  shape.computeVertexNormals();
  const picture = new three.CanvasTexture(screen),
    corners = drawn(560, 417, (g, width, height) => {
      g.fillStyle = "#000";
      g.fillRect(0, 0, width, height);
      g.fillStyle = "#fff";
      g.beginPath();
      g.roundRect(2, 2, width - 4, height - 4, 78);
      g.fill();
    });
  picture.colorSpace = three.SRGBColorSpace;
  const material = new three.MeshPhysicalMaterial({
    color: 0,
    emissive: 0xffffff,
    emissiveMap: picture,
    emissiveIntensity: 1.25,
    toneMapped: false,
    alphaMap: corners,
    transparent: true,
    roughness: 0.45,
    envMapIntensity: 0.05,
    specularIntensity: 0.35,
    clearcoat: 0.06,
    clearcoatRoughness: 0.25,
  });
  return {shape, material, picture};
}
function aerial(parent) {
  const made = group(parent, 0, HIGH / 2 + 0.02, -0.02),
    points = new three.Shape();
  for (let i = 0; i < 8; i++) {
    const a = (i * PI) / 4 + side,
      r = i % 2 ? 0.029 : 0.09;
    points[i ? "lineTo" : "moveTo"](cos(a) * r, sin(a) * r);
  }
  const star = new three.ExtrudeGeometry(points, {depth: 0.015, bevelThickness: 0.008, bevelSize: 0.005});
  star.center();
  add(made, rod(0.04, 0.055, 0.05), M.dark);
  add(made, rod(0.01, 0.014, 0.28), M.steel, [0, 0.15, 0]);
  add(made, star, lamp, [0, 0.36, 0]).castShadow = false;
  return {aerial: made, glow: halo(made, 0.5, [0, 0.36, 0.02])};
}
/** The box with its screen, vents and bolts. */
function shell(parent) {
  const {shape, material, picture} = glass(),
    z = FRONT;
  add(parent, box(WIDE, HIGH, DEEP, 0.13), M.orange);
  const plate = new three.Shape(frame(0.99, HIGH - 0.165, 0.13).map(([x, y]) => new three.Vector2(x, y)));
  const edge = {depth: 0.03, bevelThickness: 0.015, bevelSize: 0.012, bevelSegments: 3};
  add(parent, new three.ExtrudeGeometry(plate, edge), M.graphite, [0, 0.015, z - 0.012]);
  add(parent, pipe(frame(...GLASS, 0.13), 0.021, {closed: true, parts: 140}), M.steel, [0, 0.015, z + 0.03]);
  add(parent, shape, material, [0, 0.015, z + 0.034]).castShadow = false;
  add(parent, box(0.34, 0.035, 0.46, 0.015), M.graphite, [0, HIGH / 2 + 0.006, -0.02]);
  for (const x of [-0.37, 0.37]) {
    add(parent, box(0.14, 0.018, 0.36, 0.008), M.rubber, [x, HIGH / 2, -0.02]);
    for (let i = 0; i < 4; i++)
      add(parent, box(0.12, 0.02, 0.03, 0.006), M.steel, [x, HIGH / 2 + 0.006, -0.14 + i * 0.08]);
  }
  for (const x of [-1, 1])
    for (const y of [-1, 1]) {
      add(
        parent,
        rod(0.019, 0.023, 0.02, 6),
        M.steel,
        [x * 0.462, 0.015 + y * (GLASS[1] / 2 + 0.01), z + 0.034],
        ALONG_Z,
      );
      add(parent, rod(0.02, 0.023, 0.018, 6), M.steel, [x * 0.46, y * (HIGH / 2 - 0.12), -z], ALONG_Z);
    }
  for (let i = 0; i < 5; i++) add(parent, box(0.5, 0.024, 0.03, 0.008), M.rubber, [0, 0.18 - i * 0.09, -z]);
  add(parent, box(0.2, 0.016, 0.02, 0.005), M.rubber, [-0.3, 0.055 - HIGH / 2, z - 0.012]);
  add(parent, box(0.9, 0.05, 0.5, 0.02), M.dark, [0, -HIGH / 2 - 0.01, 0]);
  for (const x of [-0.42, 0.42]) add(parent, box(0.12, 0.05, 0.46, 0.02), M.rubber, [x, -HIGH / 2 - 0.05, 0]);
  const standby = new three.MeshBasicMaterial();
  for (const [x, light] of [
    [0.3, lamp],
    [0.355, lamp],
    [0.42, standby],
  ])
    add(parent, ball(0.014, 12), light, [x, 0.055 - HIGH / 2, z - 0.011]).castShadow = false;
  return {picture, standby};
}
/** The bays in both sides where the legs go, each with a roller door. */
function doors(parent) {
  const SLATS = 8,
    TOP = 0.325,
    STEP = 0.0755;
  const all = [-1, 1].map(s => {
    const bay = group(parent, s * 0.575);
    add(bay, box(0.06, 0.84, 0.6, 0.025), M.graphite);
    add(bay, box(0.03, 0.6, 0.5, 0.01), M.rubber, [s * 0.022, 0.02, 0]);
    add(bay, rod(0.05, 0.05, 0.56), M.dark, [s * 0.035, 0.34, 0], ALONG_Z);
    for (const z of [-1, 1]) {
      add(bay, box(0.05, 0.62, 0.03, 0.01), M.steel, [s * 0.038, 0.02, z * 0.262]);
      add(bay, rod(0.058, 0.058, 0.03), M.brass, [s * 0.035, 0.34, z * 0.285], ALONG_Z);
    }
    return Array.from({length: SLATS}, (_, i) =>
      add(bay, box(0.022, 0.07, 0.5, 0.009), M.orange, [s * (0.046 - i * 0.0012), 0, 0]),
    );
  });
  return shut =>
    all.forEach(door =>
      door.forEach((slat, i) => {
        slat.position.y = TOP - (i + 0.5) * STEP * shut;
      }),
    );
}

// -- legs -------------------------------------------------------------------------------
const THIGH = 0.5;
export const HIP = 0.14,
  SOLE = 0.06; // from the middle of the body to the hip, and what the sole adds to the height
function foot(parent) {
  const dome = new three.SphereGeometry(0.1785, 32, 16, 0, 7, 0, side),
    cap = new three.SphereGeometry(0.1806, 32, 16, 0, PI, 0, side);
  joint(parent, 0.079, 0.158);
  add(parent, dome, M.steel, [0, -0.137, 0.063]).scale.set(1, 0.9, 1.35);
  add(parent, cap, M.orange, [0, -0.131, 0.079]).scale.set(1.02, 0.82, 1.33);
  add(parent, box(0.37, 0.074, 0.515, 0.03), M.rubber, [0, -0.163, 0.063]);
}
function leg(parent, s) {
  const hip = group(parent, s, HIP),
    knee = group(hip, 0, -THIGH),
    ankle = group(knee, 0, -THIGH);
  joint(hip, 0.145, 0.23);
  add(hip, rod(0.06, 0.06, 0.26), M.steel, [-s * 0.2, 0, 0], ALONG_X);
  add(hip, box(0.18, 0.37, 0.2, 0.06), M.orange, [0, -0.25, 0]);
  add(hip, box(0.1, 0.25, 0.03, 0.014), M.dark, [0, -0.26, 0.1]);
  joint(knee, 0.115, 0.21);
  add(knee, rod(0.06, 0.05, 0.45), M.steel, [0, -0.25, 0]);
  add(knee, box(0.16, 0.29, 0.17, 0.05), M.orange, [0, -0.26, 0]);
  piston(knee, [0, -0.05, -0.125], [0, -0.46, -0.07]);
  foot(ankle);
  /** `high`: from the sole to the hip. `packed` folds the leg up, `inside` slides it into the body, `hangs` is for the air. */
  return ({high, packed, inside, hangs}) => {
    const a = Math.acos(Math.min(0.9995, high / (2 * THIGH))),
      mix = (from, to) => from + (to - from) * packed;
    hip.position.x = s * (0.735 + (0.33 - 0.735) * inside);
    hip.rotation.x = mix(-a, -0.2);
    knee.rotation.x = mix(2 * a, 2.95);
    ankle.rotation.x = mix(-a, 0.25) + (hangs ? 0.35 * (1 - packed) : 0);
    hip.visible = inside < 0.99;
  };
}

// -- fire, smoke and the cord -------------------------------------------------------------
function boosters(parent) {
  const fade = drawn(4, 64, (g, w, h) => {
    const light = g.createLinearGradient(0, 0, 0, h);
    light.addColorStop(0, "#000");
    light.addColorStop(0.55, "#999");
    light.addColorStop(1, "#fff");
    g.fillStyle = light;
    g.fillRect(0, 0, w, h);
  });
  const flame = (r, long, color, opacity) => {
    const shape = new three.ConeGeometry(r, long, 24, 6, true).rotateX(PI).translate(0, -long / 2, 0);
    return new three.Mesh(
      shape,
      new three.MeshBasicMaterial({
        color,
        opacity,
        alphaMap: fade,
        transparent: true,
        blending: three.AdditiveBlending,
        depthWrite: false,
        side: three.DoubleSide,
        toneMapped: false,
      }),
    );
  };
  const bell = [
    [0.05, 0.05],
    [0.06, 0],
    [0.1, -0.07],
    [0.115, -0.1],
    [0.1, -0.1],
    [0.05, -0.01],
  ].map(p => new three.Vector2(...p));
  const light = new three.PointLight(0xff8a2c, 0, 6, 1.6);
  light.position.set(0, -0.9, 0.2);
  parent.add(light);
  const jets = [-0.25, 0.25].map(x => {
    const nozzle = group(parent, x),
      fire = group(nozzle, 0, -0.1);
    add(nozzle, new three.LatheGeometry(bell, 28), M.dark);
    add(nozzle, ring(0.112, 0.01, 28), M.brass, [0, -0.1, 0], ALONG_Z);
    const cones = [
      flame(0.125, 0.95, 0xff4a08, 0.75),
      flame(0.095, 0.68, 0xff9a28, 0.85),
      flame(0.055, 0.4, 0xfff0c8, 1),
    ];
    fire.add(...cones);
    return {nozzle, fire, cones, glow: halo(fire, 0.8, [0, -0.12, 0])};
  });
  /** `power` from 0 to 1, `room` is how long a flame may be before it meets the floor, `out` brings the nozzles out. */
  return (power, room, out) => {
    light.intensity = 26 * power;
    for (const {nozzle, fire, cones, glow} of jets) {
      nozzle.position.y = -HIGH / 2 + 0.04 - 0.07 * out;
      fire.visible = power > 0.03;
      for (const cone of cones) {
        const wide = 0.85 + 0.3 * power;
        cone.scale.set(wide, Math.min(power * (0.92 + 0.4 * Math.random()) + 0.01, room), wide);
      }
      glow.material.opacity = power * 0.9;
      glow.scale.setScalar(0.5 + 0.6 * power);
    }
  };
}
function smoke(parent) {
  const texture = drawn(128, 128, g => {
    const light = g.createRadialGradient(64, 64, 4, 64, 64, 62);
    light.addColorStop(0, "rgba(226,220,214,.75)");
    light.addColorStop(0.5, "rgba(190,186,184,.32)");
    light.addColorStop(1, "rgba(170,170,175,0)");
    g.fillStyle = light;
    g.fillRect(0, 0, 128, 128);
  });
  const puffs = Array.from({length: 46}, () => {
    const sprite = new three.Sprite(
      new three.SpriteMaterial({map: texture, transparent: true, depthWrite: false, opacity: 0}),
    );
    parent.add(sprite);
    return {sprite, left: 0, full: 1, way: new three.Vector3()};
  });
  let next = 0;
  return {
    puff(count, wide) {
      for (let i = 0; i < count; i++) {
        const p = puffs[next++ % puffs.length],
          a = Math.random() * 2 * PI,
          fast = wide * (0.5 + Math.random());
        p.left = p.full = 0.9 + Math.random() * 0.8;
        p.sprite.position.set(cos(a) * 0.25, 0.1, sin(a) * 0.25);
        p.way.set(cos(a) * fast, 0.15 + Math.random() * 0.35, sin(a) * fast);
      }
    },
    move(seconds) {
      for (const p of puffs) {
        p.left = max(0, p.left - seconds);
        const age = 1 - p.left / p.full,
          size = 0.3 + age * 0.95;
        p.sprite.position.addScaledVector(p.way, seconds);
        p.sprite.position.y = max(p.sprite.position.y, size * 0.44);
        p.way.multiplyScalar(1 - 1.9 * seconds);
        p.sprite.scale.setScalar(size);
        p.sprite.material.opacity = p.left ? 0.55 * sin(PI * Math.min(1, age + 0.12)) : 0;
      }
    },
  };
}
function cord(parent) {
  const all = group(parent),
    plug = group(all),
    wire = add(all, new three.BufferGeometry(), M.rubber);
  add(plug, box(0.16, 0.1, 0.1, 0.025), M.brass, [-0.1, 0, 0]);
  add(plug, rod(0.03, 0.04, 0.08), M.dark, [-0.21, 0, 0], ALONG_X);
  for (const y of [-0.02, 0.02]) add(plug, rod(0.008, 0.008, 0.07, 8), M.steel, [0.015, y, 0], ALONG_X);
  /** `near` goes from 0, far away on the floor, to 1, in the socket at the height `y`. */
  return (shown, near, y) => {
    all.visible = shown;
    if (!shown) return;
    const x = -3.6 + 2.968 * near,
      high = 0.06 + (y - 0.06) * Math.min(1, near * 1.6);
    plug.position.set(x, high, 0.06);
    wire.geometry.dispose();
    wire.geometry = pipe(
      [
        [-6, 0.03, 0.5],
        [x - 1.5, 0.03, 0.45],
        [x - 0.75, 0.035, 0.2],
        [x - 0.45, 0.04 + (high - 0.04) * 0.7, 0.08],
        [x - 0.22, high, 0.06],
      ],
      0.022,
    );
  };
}

/** Builds all of it. What comes back are the things that move. */
export function build() {
  const all = group(null),
    rig = group(all, 0, 1),
    body = group(rig),
    glow = {lamp, WARM, COLD};
  const socket = group(body, -0.615, -0.35, 0.06);
  add(socket, rod(0.062, 0.07, 0.03), M.brass, [0, 0, 0], ALONG_X);
  return {
    all,
    rig,
    body,
    glow,
    ...shell(body),
    ...aerialParts(body),
    shut: doors(body),
    legs: [-1, 1].map(s => leg(rig, s)),
    fire: boosters(body),
    smoke: smoke(all),
    cord: cord(all),
    high: HIGH,
  };
}
const aerialParts = body => {
  const {aerial: stick, glow} = aerial(body);
  return {stick, starGlow: glow};
};
/** Camera, light and floor. The background stays clear, so the page shines through. */
export function stage(canvas) {
  const renderer = new three.WebGLRenderer({canvas, antialias: true, alpha: true}),
    scene = new three.Scene(),
    camera = new three.PerspectiveCamera(27, 2, 0.1, 60);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = three.PCFShadowMap;
  renderer.toneMapping = three.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  const maker = new three.PMREMGenerator(renderer);
  scene.environment = maker.fromScene(new three.RoomEnvironment(), 0.03).texture;
  scene.environmentIntensity = 0.5;
  maker.dispose();
  const sun = new three.DirectionalLight(0xffe2bd, 3.1),
    back = new three.DirectionalLight(0x8fb2ff, 2.1);
  sun.position.set(-3, 7, 4.5);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  sun.shadow.radius = 6;
  sun.shadow.bias = -0.0004;
  sun.shadow.normalBias = 0.02;
  Object.assign(sun.shadow.camera, {left: -3, right: 3, top: 3.5, bottom: -2});
  back.position.set(5, 4, -6);
  const floor = new three.Mesh(new three.CircleGeometry(6, 40), new three.ShadowMaterial({opacity: 0.34}));
  floor.rotation.x = -side;
  floor.receiveShadow = true;
  scene.add(sun, back, floor);
  return {renderer, scene, camera};
}

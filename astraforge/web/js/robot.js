// SPDX-License-Identifier: AGPL-3.0-only
// The robot of the home page and the chat. This file is small. The robot itself, and the 3D library, load when it is shown.
import {h, iconButton, recall, remember} from "./ui.js";

let robot = null,
  broken = false;
export const robotShown = () => !broken && recall("robot") !== "hidden";
export function showRobot(yes) {
  remember("robot", yes ? "awake" : "hidden");
}
/** Its place on a page. Each page has one at most. */
export function robotPlace(mood, {small} = {}) {
  if (!robotShown()) return null;
  return h(
    "div",
    {class: small ? "robot robot-small" : "robot", "data-mood": mood},
    small
      ? null
      : iconButton("x", "Hide the robot. Settings, Appearance brings it back", event => {
          showRobot(false);
          event.currentTarget.closest(".robot").remove();
        }),
  );
}
/** The mood on the home page. The first time with a model it wakes up, with all that belongs to it. */
export function homeMood(ready, waits) {
  const before = recall("robot");
  if (before === "hidden") return "ready";
  remember("robot", ready ? "awake" : "asleep");
  return !ready ? "asleep" : before !== "awake" ? "waking" : waits ? "waiting" : "ready";
}
/** Puts the robot where the page has a place for it. */
export async function robotComes() {
  if (!document.querySelector(".robot")) return;
  try {
    const {Robot} = await import("./robot/body.js");
    robot ??= new Robot();
    const place = document.querySelector(".robot");
    if (place) robot.enter(place, place.dataset.mood);
  } catch {
    broken = true; // this browser shows no 3D. All works without it.
    document.querySelector(".robot")?.remove();
  }
}
export const robotFeels = mood => robot?.feel(mood);
export const robotHears = text => robot?.hears(text);

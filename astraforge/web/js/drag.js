// SPDX-License-Identifier: AGPL-3.0-only
// Drag and drop for board cards: mouse, pen, touch (hold first) and keyboard.
import {h, say} from "./ui.js";

const START = 6,
  HOLD = 280,
  EDGE = 60;

/** drop(id, stateId, beforeId) saves the move. Lanes carry their state in data-state, and data-row when the board has swimlanes. */
export function enableDrag(board, drop) {
  let state = null;
  const line = h("div", {class: "drop-line", "aria-hidden": "true"});

  function begin(event) {
    const {card} = state,
      box = card.getBoundingClientRect();
    state.active = true;
    state.dx = state.x - box.left;
    state.dy = state.y - box.top;
    state.ghost = card.cloneNode(true);
    state.ghost.removeAttribute("id");
    state.ghost.classList.add("tasks-ghost");
    state.ghost.style.setProperty("width", box.width + "px");
    document.body.append(state.ghost);
    card.classList.add("dragging");
    document.documentElement.classList.add("dragging-now");
    try {
      card.setPointerCapture(event.pointerId);
    } catch {
      /* pointer already gone */
    }
    follow(event.clientX, event.clientY);
    state.timer = setInterval(edges, 16);
  }
  function follow(x, y) {
    state.px = x;
    state.py = y;
    state.ghost.style.setProperty("translate", `${x - state.dx}px ${y - state.dy}px`);
    const lane = document.elementFromPoint(x, y)?.closest(".lane");
    board.querySelectorAll(".lane.over").forEach(l => l !== lane && l.classList.remove("over"));
    if (!lane || !board.contains(lane)) {
      line.remove();
      state.lane = null;
      return;
    }
    lane.classList.add("over");
    const cards = [...lane.querySelectorAll(".task:not(.dragging)")];
    const next = cards.find(c => {
      const b = c.getBoundingClientRect();
      return y < b.top + b.height / 2;
    });
    state.lane = lane;
    state.before = next?.dataset.id || lane.querySelector(".lane-more")?.dataset.next || null; // behind the last one shown is not the end when there are more
    lane.querySelector(".lane-cards").insertBefore(line, next || lane.querySelector(".lane-more"));
  }
  function edges() {
    const scroller = board.parentElement,
      b = scroller.getBoundingClientRect(),
      push = (at, low, high) => (at < low + EDGE ? -10 : at > high - EDGE ? 10 : 0);
    const left = scroller.scrollLeft,
      top = scroller.scrollTop;
    scroller.scrollBy(push(state.px, b.left, b.right), push(state.py, b.top, b.bottom));
    if (scroller.scrollLeft !== left || scroller.scrollTop !== top) follow(state.px, state.py);
  }
  function finish(save) {
    if (!state) return;
    const {card, active, lane, before, ghost} = state;
    clearTimeout(state.hold);
    clearInterval(state.timer);
    ghost?.remove();
    line.remove();
    card.classList.remove("dragging");
    document.documentElement.classList.remove("dragging-now");
    board.querySelectorAll(".lane.over").forEach(l => l.classList.remove("over"));
    state = null;
    if (!active) return;
    board.addEventListener("click", stop, {capture: true, once: true}); // a drag is not a click
    setTimeout(() => board.removeEventListener("click", stop, {capture: true}), 0);
    if (save && lane) drop(card.dataset.id, lane.dataset.state, before);
  }
  const stop = event => {
    event.stopPropagation();
    event.preventDefault();
  };

  board.addEventListener("pointerdown", event => {
    const card = event.target.closest(".task");
    if (!card || event.button || state) return;
    state = {card, x: event.clientX, y: event.clientY, touch: event.pointerType === "touch"};
    if (state.touch) state.hold = setTimeout(() => state && begin(event), HOLD);
  });
  board.addEventListener("pointermove", event => {
    if (!state) return;
    if (state.active) {
      event.preventDefault();
      follow(event.clientX, event.clientY);
      return;
    }
    if (Math.hypot(event.clientX - state.x, event.clientY - state.y) < START) return;
    if (state.touch) {
      clearTimeout(state.hold);
      state = null;
    } else begin(event); // moving early on touch means scrolling
  });
  board.addEventListener("pointerup", () => finish(true));
  board.addEventListener("pointercancel", () => finish(false));
  board.addEventListener(
    "touchmove",
    event => {
      if (state?.active) event.preventDefault();
    },
    {passive: false},
  );
  board.addEventListener("dragstart", event => event.preventDefault());
  const escape = event => {
    if (!board.isConnected) return document.removeEventListener("keydown", escape);
    if (event.key === "Escape" && state?.active) {
      finish(false);
      say("Move cancelled");
    }
  };
  document.addEventListener("keydown", escape);

  // Keyboard: Ctrl or Alt with an arrow moves the focused card.
  board.addEventListener("keydown", event => {
    const card = event.target.closest(".task");
    if (!card || !(event.ctrlKey || event.altKey || event.metaKey) || !event.key.startsWith("Arrow")) return;
    event.preventDefault();
    const lane = card.closest(".lane"),
      row = [...board.querySelectorAll(".lane")].filter(l => l.dataset.row === lane.dataset.row),
      column = row.indexOf(lane),
      cards = [...lane.querySelectorAll(".task")],
      at = cards.indexOf(card),
      state = lane.dataset.state;
    if (event.key === "ArrowLeft" && column > 0) drop(card.dataset.id, row[column - 1].dataset.state, null, true);
    if (event.key === "ArrowRight" && column < row.length - 1)
      drop(card.dataset.id, row[column + 1].dataset.state, null, true);
    if (event.key === "ArrowUp" && at > 0) drop(card.dataset.id, state, cards[at - 1].dataset.id, true);
    if (event.key === "ArrowDown" && at < cards.length - 1)
      drop(card.dataset.id, state, cards[at + 2]?.dataset.id || null, true);
  });
}

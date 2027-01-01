// SPDX-License-Identifier: AGPL-3.0-only
// Paste provenance follows edits. Wire offsets are Unicode code points, DOM
// selection offsets are UTF-16. Unknown edits are marked conservatively.
export const toDOM = (text, ranges) =>
  ranges.map(([a, b]) => [Array.from(text).slice(0, a).join("").length, Array.from(text).slice(0, b).join("").length]);
export const toWire = (text, ranges) =>
  ranges.map(([a, b]) => [Array.from(text.slice(0, a)).length, Array.from(text.slice(0, b)).length]);
/** A short pasted request that is the whole message is understood as one. `sent_alone` on the server decides. */
export const sentAlone = (text, ranges) => {
  const letters = Array.from(text);
  for (const [a, b] of ranges) letters.fill(" ", a, b);
  return (
    ranges.length > 0 &&
    !letters.join("").trim() &&
    text.length <= 2000 &&
    !/\n\s*\n|^\s*(>|from:|subject:)/im.test(text)
  );
};
export function replaceRanges(ranges, start, end, length, pasted) {
  const shift = length - (end - start),
    result = [];
  for (const [a, b] of ranges) {
    if (a < start) result.push([a, Math.min(b, start)]);
    if (b > end) result.push([Math.max(a, end) + shift, b + shift]);
  }
  if (pasted && length) result.push([start, start + length]);
  const merged = [];
  for (const [a, b] of result.filter(([a, b]) => a < b).sort((x, y) => x[0] - y[0])) {
    if (merged.length && a <= merged.at(-1)[1]) merged.at(-1)[1] = Math.max(b, merged.at(-1)[1]);
    else merged.push([a, b]);
  }
  return merged;
}
export function editedRanges(old, text, ranges, start, end, type) {
  if (old === text) return ranges;
  if (type === "historyUndo" || type === "historyRedo" || type === "insertFromDrop" || type === "insertFromPaste")
    return text ? [[0, text.length]] : [];
  if (start === end && text.length < old.length && type === "deleteContentBackward") start -= old.length - text.length;
  if (start === end && text.length < old.length && type === "deleteContentForward") end += old.length - text.length;
  const length = text.length - old.length + end - start;
  if (
    start >= 0 &&
    end >= start &&
    length >= 0 &&
    old.slice(0, start) === text.slice(0, start) &&
    old.slice(end) === text.slice(start + length)
  )
    return replaceRanges(ranges, start, end, length, false);
  return ranges.length && text ? [[0, text.length]] : [];
}
export function trackPaste(box, initial, changed) {
  let ranges = toDOM(box.value, initial || []),
    before = null,
    last = box.value;
  const update = () => {
    last = box.value;
    changed(toWire(last, ranges));
  };
  box.addEventListener("beforeinput", e => {
    before = [box.value, box.selectionStart, box.selectionEnd, e.inputType];
  });
  box.addEventListener("input", e => {
    if (!before && box.value === last) {
      update();
      return;
    }
    const [old, start, end, type] = before || [last, 0, last.length, e.inputType];
    // Unknown browser edit must not silently promote pasted text.
    ranges = before
      ? editedRanges(old, box.value, ranges, start, end, type)
      : ranges.length && box.value
        ? [[0, box.value.length]]
        : e.inputType === "insertFromPaste" && box.value
          ? [[0, box.value.length]]
          : [];
    before = null;
    update();
  });
  box.addEventListener("paste", e => {
    if (e.clipboardData?.files.length) return;
    const text = e.clipboardData?.getData("text/plain") || "";
    if (!text) return;
    e.preventDefault();
    const start = box.selectionStart,
      end = box.selectionEnd;
    box.setRangeText(text, start, end, "end");
    ranges = replaceRanges(ranges, start, end, box.value.length - last.length + end - start, true);
    before = null;
    update();
    // The normal composer input handler measures its new text.
    box.dispatchEvent(new Event("input", {bubbles: true}));
  });
}

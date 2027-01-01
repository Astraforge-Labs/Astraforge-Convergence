// SPDX-License-Identifier: AGPL-3.0-only
// Renders a safe subset of Markdown by building DOM nodes. HTML in the text stays text.
import {h, link} from "./ui.js";

/** What the text belongs to: `refs` are the items that AstraForge looked up, by number, and `links` is false when a model may have read other people's text. */
let refs = {},
  links = true;
/** Something in a connected tool. The address came from that tool, so its host stands beside the label. */
function outside(url, label, title) {
  let host = "";
  try {
    const u = new URL(url);
    if (u.protocol === "https:") host = u.host;
  } catch {
    /* no link then */
  }
  return host
    ? h(
        "a",
        {class: "ref ref-web", href: url, target: "_blank", rel: "noopener noreferrer", title: `${title}, at ${host}`},
        label,
        h("span", {class: "sr-only"}, `, opens ${host}`),
      )
    : h("span", {}, label);
}
/** The app makes these links, never the model. Opening one asks the server again who may see the item. */
export const refLink = ([kind, id, label, title]) =>
  kind === "web"
    ? outside(id, label, title)
    : h(
        "a",
        {
          class: "ref",
          href: `#open/${kind}/${id}`,
          title,
          "aria-label": title.includes(label) ? title : `${label}: ${title}`,
        },
        label,
      );

function inline(text) {
  const out = [],
    pattern =
      /(`+)([\s\S]+?)\1|\*\*([^*\n]+)\*\*|(?<![\w*])\*([^*\s][^*\n]*)\*(?!\w)|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)|\[(\d{1,4}(?:\s*,\s*\d{1,4})*)\](?!\()/g;
  let last = 0;
  for (const m of text.matchAll(pattern)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    if (m[1]) out.push(h("code", {}, m[2].trim()));
    else if (m[3]) out.push(h("strong", {}, inline(m[3])));
    else if (m[4]) out.push(h("em", {}, inline(m[4])));
    else if (m[7]) {
      const known = m[7]
        .split(",")
        .map(n => refs[n.trim()])
        .filter(Boolean);
      out.push(...(known.length ? known.flatMap(k => [refLink(k), " "]).slice(0, -1) : [m[0]]));
    } else out.push(links ? link(m[6], m[5]) : `${m[5]} (${m[6]})`);
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
const cells = line =>
  line
    .trim()
    .replace(/^\||\|$/g, "")
    .split(/(?<!\\)\|/)
    .map(c => c.trim().replaceAll("\\|", "|"));
const ITEM = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;

function list(lines, start) {
  const first = lines[start].match(ITEM),
    indent = first[1].length,
    ordered = /\d/.test(first[2]);
  const node = h(ordered ? "ol" : "ul", ordered ? {start: parseInt(first[2], 10)} : {});
  let i = start;
  while (i < lines.length) {
    const m = lines[i].match(ITEM);
    if (m && m[1].length > indent + 1 && node.lastChild) {
      const [child, next] = list(lines, i);
      node.lastChild.append(child);
      i = next;
      continue;
    }
    if (m && Math.abs(m[1].length - indent) <= 1 && /\d/.test(m[2]) === ordered) {
      node.append(h("li", {}, inline(m[3])));
      i++;
      continue;
    }
    if (!m && /^\s{2,}\S/.test(lines[i]) && node.lastChild) {
      node.lastChild.append(" ", ...inline(lines[i].trim()));
      i++;
      continue;
    }
    if (!lines[i].trim() && ITEM.test(lines[i + 1] || "")) {
      i++;
      continue;
    }
    break;
  }
  return [node, i];
}

export function markdown(text, options) {
  if (!options) return blocks(text);
  [refs, links] = [options.refs || {}, options.links !== false];
  try {
    return blocks(text);
  } finally {
    [refs, links] = [{}, true];
  }
}
function blocks(text) {
  const lines = text.replaceAll("\r\n", "\n").split("\n"),
    out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i],
      fence = line.match(/^\s*(`{3,}|~{3,})/);
    if (!line.trim()) {
      i++;
      continue;
    }
    if (fence) {
      const code = [];
      for (i++; i < lines.length && !lines[i].trim().startsWith(fence[1]); i++) code.push(lines[i]);
      i++;
      out.push(h("pre", {tabindex: "0"}, h("code", {}, code.join("\n"))));
      continue;
    }
    const title = line.match(/^(#{1,6})\s+(.*)$/);
    if (title) {
      out.push(h(title[1].length < 3 ? "h2" : "h3", {}, inline(title[2])));
      i++;
      continue;
    }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      out.push(h("hr"));
      i++;
      continue;
    }
    if (
      line.includes("|") &&
      /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(lines[i + 1] || "") &&
      lines[i + 1].includes("|")
    ) {
      const heads = cells(line),
        rows = [];
      for (i += 2; i < lines.length && lines[i].includes("|") && lines[i].trim(); i++) rows.push(cells(lines[i]));
      out.push(
        h(
          "div",
          {class: "table-wrap"},
          h(
            "table",
            {},
            h(
              "thead",
              {},
              h(
                "tr",
                {},
                heads.map(c => h("th", {}, inline(c))),
              ),
            ),
            h(
              "tbody",
              {},
              rows.map(r =>
                h(
                  "tr",
                  {},
                  heads.map((_, n) => h("td", {}, inline(r[n] || ""))),
                ),
              ),
            ),
          ),
        ),
      );
      continue;
    }
    if (ITEM.test(line)) {
      const [node, next] = list(lines, i);
      out.push(node);
      i = next;
      continue;
    }
    if (line.startsWith(">")) {
      const quote = [];
      for (; i < lines.length && lines[i].startsWith(">"); i++) quote.push(lines[i].replace(/^>\s?/, ""));
      out.push(h("blockquote", {}, blocks(quote.join("\n"))));
      continue;
    }
    const words = [];
    for (
      ;
      i < lines.length &&
      lines[i].trim() &&
      !/^\s*(`{3,}|~{3,}|#{1,6}\s|>)/.test(lines[i]) &&
      !(words.length && ITEM.test(lines[i]));
      i++
    )
      words.push(lines[i]);
    out.push(h("p", {}, inline(words.join("\n"))));
  }
  return out;
}

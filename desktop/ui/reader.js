"use strict";
/* Her markdown → DOM: the one renderer of both pages, the window (desktop/ui/app.js) and the admin panel, which serves
   this same file at /static/reader.js (v5.9 LUMI-382; until then a part of the window's app.js, v4.1 LUMI-304).

   Every piece of her text goes through a text node, never through HTML: tags in it are shown as typed. A relative link
   opens her other file through the page and only inside her sandbox — out of it the link stays text; an http / https
   address is shown whole and followed only by its own button; any other scheme is never a link. A picture is loaded only
   by a path inside the sandbox with a picture's extension, by the page's own fetch.

   What differs between the pages comes in as the host:
     plain                       prose without files (the journal, her day's reading): no link into them, no picture
     open(path, isDir, anchor)   a relative link or a picture was pressed
     jump(slug)                  a link to a heading of the same text
     picture(path)               → a promise of the address the picture is shown from
     external(href)              the button beside an http / https address
     words                       {external, open, openFile(path)}: a title, the button's text, a title */
const PICTURE_EXT = /\.(png|jpe?g|gif|webp)$/i;
const READER_INLINE = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\n]+\*)|(\[([^[\]\n]+)\]\(([^)\s]{1,2000})\))|(https?:\/\/[^\s<>"'«»`]+)/;
const MD_STARTS = /^(#{1,4}\s|```|>|\||!\[|\s*[-*]\s|\s*\d+\.\s|---\s*$)/;

function readerNode(tag, attrs, kids) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs || {})) {
    if (name === "class") node.className = value;
    else if (name === "onclick") node.addEventListener("click", value);
    else node.setAttribute(name, value);
  }
  for (const kid of kids || []) node.append(typeof kid === "string" ? document.createTextNode(kid) : kid);
  return node;
}

/* v4.5 LUMI-326: a bare http / https address ends at a space, a quote, «» or <>; trailing punctuation and a bracket it
   didn't open stay outside it. → [the address or "" when nothing is left of it, the text after it] */
function bareUrl(raw) {
  const count = (ch) => raw.split(ch).length - 1;
  const unopened = { ")": count(")") - count("("), "]": count("]") - count("[") };  // counted once: an address may be the whole text
  let end = raw.length;
  for (; end; end -= 1) {
    const last = raw[end - 1];
    if (unopened[last] > 0) unopened[last] -= 1;
    else if (!/[.,;:!?…*_]/.test(last)) break;
  }
  const url = raw.slice(0, end);
  return /^https?:\/\/[^/?#\s]+/i.test(url) ? [url, raw.slice(url.length)] : ["", raw];
}

function resolveIn(base, href) {  // a relative href against her file's folder → a sandbox path, or null if it leaves it
  if (!href || /^[a-z][a-z0-9+.-]*:/i.test(href) || href.startsWith("/")) return null;
  let rel = href;
  try { rel = decodeURIComponent(href); } catch (e) { /* keep it as written */ }
  const parts = base ? base.split("/") : [];
  for (const seg of rel.split("/")) {
    if (seg === "..") { if (!parts.length) return null; parts.pop(); }
    else if (seg && seg !== ".") parts.push(seg);
  }
  return parts.join("/");
}

function slugOf(text) {
  return String(text).toLowerCase().replace(/[`*_[\]()]/g, "").trim().replace(/[^\p{L}\p{N}\s-]/gu, "").replace(/\s+/g, "-");
}

function readerLink(host, label, href, base) {
  if (host.plain && !/^https?:\/\//i.test(href)) return document.createTextNode(label);  // v4.3: the journal's prose
  if (/^https?:\/\//i.test(href)) {  // external: shown with its address, never followed in this page
    const open = readerNode("button", { type: "button", class: "xopen", onclick: () => host.external(href) }, [host.words.open]);
    if (label === null) return readerNode("span", { class: "xlink" }, [readerNode("span", { class: "xaddr" }, [href]), " ", open]);  // LUMI-326: a bare address
    const addr = href.replace(/^https?:\/\//i, "").replace(/\/$/, "");
    return readerNode("span", { class: "xlink", title: host.words.external }, [readerNode("span", { class: "xtext" }, [label]), " ",
      readerNode("span", { class: "xaddr" }, [`↗ ${addr}`]), " ", open]);
  }
  if (href.startsWith("#")) {
    return readerNode("button", { type: "button", class: "ilink", onclick: () => host.jump(href.slice(1)) }, [label]);
  }
  const hash = href.indexOf("#");
  const pathPart = hash < 0 ? href : href.slice(0, hash);
  const anchor = hash < 0 ? null : href.slice(hash + 1);
  const target = resolveIn(base, pathPart);
  if (target === null || (!target && !pathPart.endsWith("/"))) return document.createTextNode(label);  // out of her sandbox
  return readerNode("button", { type: "button", class: "ilink", title: host.words.openFile(target),
    onclick: () => host.open(target, pathPart.endsWith("/"), anchor) }, [label]);
}

function readerInline(host, text, base) {
  const out = [];
  let rest = text;
  while (rest) {
    const m = READER_INLINE.exec(rest);
    if (!m) { out.push(rest); break; }
    if (m.index) out.push(rest.slice(0, m.index));
    const tok = m[0];
    if (m[1]) out.push(readerNode("code", { class: "icode" }, [tok.slice(1, -1)]));
    else if (m[2]) out.push(readerNode("strong", {}, readerInline(host, tok.slice(2, -2), base)));
    else if (m[3]) out.push(readerNode("em", {}, readerInline(host, tok.slice(1, -1), base)));
    else if (m[4]) out.push(readerLink(host, m[5], m[6], base));
    else {  // v4.5 LUMI-326: a bare address
      const [url, after] = bareUrl(tok);
      if (url) out.push(readerLink(host, null, url, base));
      if (after) out.push(after);
    }
    rest = rest.slice(m.index + tok.length);
  }
  return out;
}

function readerPicture(host, alt, src, base) {
  if (/^https?:\/\//i.test(src)) return readerNode("p", {}, [readerLink(host, alt || src, src, base)]);
  if (host.plain) return readerNode("p", {}, [alt || src]);  // v4.3: the journal's prose loads no picture
  const path = resolveIn(base, src);
  if (!path || !PICTURE_EXT.test(path)) return readerNode("p", {}, [alt || src]);
  const img = readerNode("img", { class: "rimg", alt: alt || path });
  const cap = readerNode("figcaption", { class: "rcap" }, [[alt, path].filter(Boolean).join(" · ")]);
  const fig = readerNode("figure", { class: "rfig" }, [readerNode("button", { type: "button", class: "rthumb",
    "aria-label": host.words.openFile(path), onclick: () => host.open(path, false, null) }, [img]), cap]);
  img.addEventListener("load", () => {
    cap.textContent = [alt, path, `${img.naturalWidth} × ${img.naturalHeight}`].filter(Boolean).join(" · ");
  }, { once: true });
  host.picture(path).then((url) => { img.src = url; }).catch(() => fig.classList.add("broken"));
  return fig;
}

/* headings h1–h4, fences, rules, a picture on its own line, quotes, pipe tables, lists, paragraphs; inline code, bold,
   italic and links — everything else is literal text. → {blocks: [node], heads: [{n, text, slug, node}]} */
function readerBlocks(host, src, base) {
  const lines = String(src || "").replace(/\r\n?/g, "\n").split("\n");
  const blocks = [];
  const heads = [];
  const cells = (row) => row.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
  const row = (tag, attrs, texts) => readerNode("tr", {}, texts.map((c) => readerNode(tag, attrs, readerInline(host, c, base))));
  let i = 0;
  let m;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    if ((m = /^(#{1,4})\s+(.*)$/.exec(line))) {
      const node = readerNode(`h${m[1].length}`, { class: "rh" }, readerInline(host, m[2], base));
      heads.push({ n: m[1].length, text: m[2].replace(/[`*]/g, ""), slug: slugOf(m[2]), node });
      blocks.push(node);
      i++;
      continue;
    }
    if (/^```/.test(line)) {
      const buf = [];
      i++;
      while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      blocks.push(readerNode("pre", { class: "rcode" }, [buf.join("\n")]));
      continue;
    }
    if (/^---\s*$/.test(line)) { blocks.push(readerNode("hr", { class: "rrule" })); i++; continue; }
    if ((m = /^!\[([^\]]*)\]\(([^)\s]+)\)\s*$/.exec(line))) { blocks.push(readerPicture(host, m[1], m[2], base)); i++; continue; }
    if (/^>/.test(line)) {
      const buf = [];
      while (i < lines.length && /^>/.test(lines[i])) buf.push(lines[i++].replace(/^>\s?/, ""));
      blocks.push(readerNode("blockquote", { class: "rquote" }, readerInline(host, buf.join(" "), base)));
      continue;
    }
    if (/^\|/.test(line)) {
      const rows = [];
      while (i < lines.length && /^\|/.test(lines[i])) rows.push(lines[i++]);
      const sep = rows.length > 1 && /^\|?\s*:?-{2,}/.test(rows[1].trim());
      const body = (sep ? rows.slice(2) : rows).map(cells);
      const head = sep ? [readerNode("thead", {}, [row("th", { class: "kicker" }, cells(rows[0]))])] : [];
      blocks.push(readerNode("div", { class: "rtable" }, [readerNode("table", {},
        [...head, readerNode("tbody", {}, body.map((r) => row("td", {}, r)))])]));
      continue;
    }
    if (/^\s*([-*]|\d+\.)\s+/.test(line)) {
      const ordered = /^\s*\d+\./.test(line);
      const items = [];
      while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*([-*]|\d+\.)\s+/, ""));
      blocks.push(readerNode(ordered ? "ol" : "ul", { class: "rlist" }, items.map((it) => readerNode("li", {}, readerInline(host, it, base)))));
      continue;
    }
    const buf = [];
    do { buf.push(lines[i++]); } while (i < lines.length && lines[i].trim() && !MD_STARTS.test(lines[i]));
    blocks.push(readerNode("p", { class: "rp" }, readerInline(host, buf.join(" "), base)));
  }
  return { blocks, heads };
}

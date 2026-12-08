/* Shared Word-like A4 Smart Pagination, Responsive Viewport Scaler (Desktop / Fold 7 Inner & Cover), and WYSIWYG PDF Print */
(function (global) {
  'use strict';

  const PAGE_BREAK_MIN_SPACE_MM = 22;
  const ATOMIC_BLOCK_RE = /(^|\s)(corp-[\w-]+|a4-page-break)(\s|$)/;
  const IGNORE_TAGS = new Set(['META', 'TITLE', 'LINK', 'HEAD', 'STYLE', 'SCRIPT', 'NOSCRIPT']);
  let splitSeq = 0;

  function mmToPx(mm) {
    return (mm * 96) / 25.4;
  }

  function isKeepWithNext(el) {
    if (!el || el.nodeType !== 1) return false;
    if (/^H[1-6]$/.test(el.tagName)) return true;
    if (el.tagName === 'P') {
      const t = (el.textContent || '').trim();
      if (!t) return false;
      if (t.length < 100 && /[:：]$/.test(t)) return true;
      const fe = el.firstElementChild;
      if (el.children.length === 1 && fe && fe.tagName === 'STRONG' && fe.textContent.trim() === t && t.length < 120) {
        return true;
      }
    }
    return false;
  }

  function flattenBlocks(container) {
    const out = [];
    const walk = (node) => {
      Array.from(node.childNodes).forEach((n) => {
        if (n.nodeType === 3) {
          if (n.textContent.trim()) {
            const p = document.createElement('p');
            p.textContent = n.textContent.trim();
            out.push(p);
          }
          return;
        }
        if (n.nodeType !== 1) return;
        if (IGNORE_TAGS.has(n.tagName)) return;
        const cls = typeof n.className === 'string' ? n.className : '';
        const isWrapper =
          ['DIV', 'SECTION', 'ARTICLE', 'MAIN'].includes(n.tagName) &&
          !ATOMIC_BLOCK_RE.test(cls) &&
          !n.getAttribute('style') &&
          n.children.length > 1;
        if (isWrapper) {
          walk(n);
          return;
        }
        out.push(n);
      });
    };
    walk(container);
    return out;
  }

  function createSheet(host, orient, editable) {
    const sheet = document.createElement('div');
    sheet.className = `a4-sheet ${orient}`;
    const body = document.createElement('div');
    body.className = 'a4-sheet-body a4-editor';
    if (editable) {
      body.contentEditable = 'true';
      body.spellcheck = true;
    }
    const foot = document.createElement('div');
    foot.className = 'a4-sheet-footer';
    sheet.append(body, foot);
    host.appendChild(sheet);
    return { sheet, body, foot };
  }

  function overflows(body, limit) {
    return body.scrollHeight > limit + 1;
  }

  function splitRows(table, body, limit, force) {
    const rows = Array.from(table.tBodies[0]?.rows || []);
    if (rows.length < 2) return null;
    const thead = table.tHead;
    const part = table.cloneNode(false);
    if (thead) part.appendChild(thead.cloneNode(true));
    const tb = document.createElement('tbody');
    part.appendChild(tb);
    body.appendChild(part);
    let moved = 0;
    for (const r of rows) {
      tb.appendChild(r.cloneNode(true));
      if (overflows(body, limit)) {
        tb.removeChild(tb.lastChild);
        break;
      }
      moved++;
    }
    if (moved < 1 || (!force && moved < 2 && rows.length >= 3)) {
      body.removeChild(part);
      return null;
    }
    if (moved === rows.length) return { rest: null };
    const rest = table.cloneNode(false);
    if (thead) rest.appendChild(thead.cloneNode(true));
    const tb2 = document.createElement('tbody');
    rows.slice(moved).forEach((r) => tb2.appendChild(r.cloneNode(true)));
    rest.appendChild(tb2);
    return { rest };
  }

  function splitListItems(list, body, limit, force) {
    const items = Array.from(list.children).filter((c) => c.tagName === 'LI');
    if (items.length === 0) return null;
    const part = list.cloneNode(false);
    body.appendChild(part);
    let moved = 0;
    for (const li of items) {
      part.appendChild(li.cloneNode(true));
      if (overflows(body, limit)) {
        part.removeChild(part.lastChild);
        break;
      }
      moved++;
    }
    if (moved === 0 && force && items.length >= 1) {
      const firstLi = items[0];
      const nestedList = Array.from(firstLi.children).find((c) => c.tagName === 'UL' || c.tagName === 'OL');
      if (nestedList) {
        const liHead = firstLi.cloneNode(true);
        const nlInHead = Array.from(liHead.children).find((c) => c.tagName === nestedList.tagName);
        if (nlInHead) nlInHead.remove();
        part.appendChild(liHead);
        if (!overflows(body, limit)) {
          const spNested = splitListItems(nestedList, liHead, limit, true);
          const rest = list.cloneNode(false);
          const contLi = document.createElement('li');
          contLi.className = 'a4-cont-li';
          contLi.appendChild(spNested && spNested.rest ? spNested.rest : nestedList.cloneNode(true));
          rest.appendChild(contLi);
          items.slice(1).forEach((li) => rest.appendChild(li.cloneNode(true)));
          return { rest: rest.children.length ? rest : null };
        }
        part.removeChild(liHead);
      }
      body.removeChild(part);
      return null;
    }
    if (moved < 1) {
      body.removeChild(part);
      return null;
    }
    if (!force && moved >= 2 && items.length - moved === 1 && items[items.length - 1].textContent.trim().length < 60) {
      part.removeChild(part.lastChild);
      moved--;
    }
    if (moved === items.length) return { rest: null };
    const rest = list.cloneNode(false);
    if (list.tagName === 'OL') {
      rest.setAttribute('start', String((parseInt(list.getAttribute('start') || '1', 10) || 1) + moved));
    }
    items.slice(moved).forEach((li) => rest.appendChild(li.cloneNode(true)));
    return { rest };
  }

  function sliceTextRange(src, start, end) {
    const clone = src.cloneNode(true);
    const walker = document.createTreeWalker(clone, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    let pos = 0;
    nodes.forEach((tn) => {
      const len = tn.data.length;
      const a = Math.max(start, pos);
      const b = Math.min(end, pos + len);
      if (b <= a) tn.parentNode.removeChild(tn);
      else tn.data = tn.data.slice(a - pos, b - pos);
      pos += len;
    });
    clone.querySelectorAll('strong,b,em,i,u,mark,span,a,code').forEach((el) => {
      if (!el.textContent) el.remove();
    });
    return clone;
  }

  function splitParagraph(p, body, limit) {
    const full = p.textContent || '';
    if (full.length < 120) return null;
    const breaks = [];
    if (global.Intl && Intl.Segmenter) {
      try {
        const seg = new Intl.Segmenter('th', { granularity: 'word' });
        for (const s of seg.segment(full)) if (s.index > 0) breaks.push(s.index);
      } catch (_) {
        /* fallback */
      }
    }
    if (breaks.length < 4) {
      breaks.length = 0;
      for (let i = 1; i < full.length; i++) if (/\s/.test(full[i])) breaks.push(i);
    }
    if (breaks.length < 4) return null;
    let lo = 0;
    let hi = breaks.length - 1;
    let best = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      const part = sliceTextRange(p, 0, breaks[mid]);
      body.appendChild(part);
      const ok = !overflows(body, limit);
      body.removeChild(part);
      if (ok) {
        best = mid;
        lo = mid + 1;
      } else {
        hi = mid - 1;
      }
    }
    if (best < 0) return null;
    const cut = breaks[best];
    const lineH = parseFloat(getComputedStyle(body).lineHeight) || 20;
    const head = sliceTextRange(p, 0, cut);
    const tail = sliceTextRange(p, cut, full.length);
    body.appendChild(head);
    if (head.offsetHeight < lineH * 1.9 || full.length - cut < 40) {
      body.removeChild(head);
      return null;
    }
    tail.classList.add('a4-cont');
    if (tail.firstChild && tail.firstChild.nodeType === 3) {
      tail.firstChild.data = tail.firstChild.data.replace(/^\s+/, '');
    }
    return { rest: tail };
  }

  function splitBoxWithList(box, body, limit, force) {
    const list = Array.from(box.children).find((c) => c.tagName === 'UL' || c.tagName === 'OL');
    if (!list) return null;
    const part = box.cloneNode(true);
    const partList = Array.from(part.children).find((c) => c.tagName === list.tagName);
    if (!partList) return null;
    partList.remove();
    body.appendChild(part);
    if (overflows(body, limit)) {
      body.removeChild(part);
      return null;
    }
    const sp = splitListItems(list, part, limit, force);
    if (!sp) {
      body.removeChild(part);
      return null;
    }
    if (!sp.rest) return { rest: null };
    const restBox = box.cloneNode(false);
    restBox.appendChild(sp.rest);
    return { rest: restBox };
  }

  function trySplit(el, body, limit, force) {
    splitSeq += 1;
    const sid = el.dataset?.split || `s${splitSeq}`;
    let sp = null;
    if (el.tagName === 'TABLE') sp = splitRows(el, body, limit, force);
    else if (el.tagName === 'UL' || el.tagName === 'OL') sp = splitListItems(el, body, limit, force);
    else if (el.tagName === 'P' || el.tagName === 'BLOCKQUOTE') sp = splitParagraph(el, body, limit);
    else if (el.tagName === 'DIV') sp = splitBoxWithList(el, body, limit, force);
    if (sp && sp.rest) {
      const part = body.lastElementChild;
      if (part) part.dataset.split = sid;
      sp.rest.dataset.split = sid;
    }
    return sp;
  }

  function polishDocumentDom(root) {
    if (!root) return;
    // 1. Deduplicate repeated prefix labels inside a single UL/OL (e.g. "ประเด็นปัญหา:", "Action Item:")
    root.querySelectorAll('ul, ol').forEach((list) => {
      const items = Array.from(list.children).filter((c) => c.tagName === 'LI');
      if (items.length < 2) return;
      const getLead = (li) => {
        const firstEl = li.firstElementChild;
        if (firstEl && (firstEl.tagName === 'STRONG' || firstEl.tagName === 'B')) {
          const prevTxt = (li.firstChild && li.firstChild.nodeType === 3) ? li.firstChild.textContent.trim() : '';
          if (!prevTxt) {
            const t = (firstEl.textContent || '').trim();
            const m = t.match(/^([^:：]{2,40})\s*[:：]\s*$/);
            if (m) return { key: m[1].replace(/\s+/g, ' ').toLowerCase(), type: 'el', el: firstEl };
          }
        }
        const firstNode = li.firstChild;
        if (firstNode && firstNode.nodeType === 3) {
          const m = firstNode.data.match(/^\s*([^:：\n]{2,40})\s*[:：]\s*/);
          if (m) return { key: m[1].replace(/\s+/g, ' ').toLowerCase(), type: 'text', node: firstNode, len: m[0].length };
        }
        return null;
      };
      const leads = items.map(getLead);
      const counts = {};
      leads.forEach((ld) => { if (ld) counts[ld.key] = (counts[ld.key] || 0) + 1; });
      leads.forEach((ld) => {
        if (!ld || counts[ld.key] < 2) return;
        if (ld.type === 'el') {
          const next = ld.el.nextSibling;
          ld.el.remove();
          if (next && next.nodeType === 3) next.data = next.data.replace(/^\s+/, '');
        } else if (ld.type === 'text') {
          ld.node.data = ld.node.data.slice(ld.len);
        }
      });
    });

    // 2. Hierarchical numbering: H2 -> 1., 2., 3. and H3 -> 1.1, 1.2, 2.1, 2.2
    let h2 = 0;
    let h3 = 0;
    root.querySelectorAll('h2, h3').forEach((el) => {
      if (el.closest('.corp-letterhead, .corp-exec-box, .corp-review-box, .corp-web-ref')) return;
      const stripNum = (node) => {
        const tw = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
        const first = tw.nextNode();
        if (first) {
          first.data = first.data
            .replace(/^\s*(?:\d+(?:\.\d+)*[\.\)]?|[๑-๙๐]+\.)\s*/, '')
            .replace(/^\s*ช่วงที่\s*\d+\s*[:：\-–—]\s*/, '');
        }
      };
      stripNum(el);
      if (el.tagName === 'H2') {
        h2 += 1;
        h3 = 0;
        el.insertBefore(document.createTextNode(`${h2}. `), el.firstChild);
      } else {
        if (h2 === 0) h2 = 1;
        h3 += 1;
        el.insertBefore(document.createTextNode(`${h2}.${h3} `), el.firstChild);
      }
    });
  }

  function paginateHtml(html, host, orient, options) {
    const editable = Boolean(options && options.editable);
    const o = orient === 'landscape' ? 'landscape' : 'portrait';
    host.innerHTML = '';
    const src = document.createElement('div');
    src.innerHTML = html || '<p><br></p>';
    if (!options || options.polish !== false) polishDocumentDom(src);
    const queue = flattenBlocks(src);
    const pages = [createSheet(host, o, editable)];
    let page = pages[0];
    const limit = page.body.clientHeight;
    if (!limit) return 0;
    const minSpace = mmToPx(PAGE_BREAK_MIN_SPACE_MM);
    const newPage = () => {
      page = createSheet(host, o, editable);
      pages.push(page);
    };
    let guard = 0;

    while (queue.length && guard++ < 5000) {
      const node = queue.shift();
      if (node.classList?.contains('a4-page-break')) {
        if (page.body.childNodes.length) newPage();
        if (pages.length > 1) page.sheet.dataset.forcedBreak = '1';
        continue;
      }
      if (node.tagName === 'HR' && !page.body.childNodes.length) continue;
      const el = node.cloneNode(true);
      page.body.appendChild(el);
      if (!overflows(page.body, limit)) continue;
      page.body.removeChild(el);

      if (page.body.childNodes.length && limit - page.body.scrollHeight > minSpace) {
        const sp = trySplit(el, page.body, limit, false);
        if (sp) {
          if (sp.rest) {
            newPage();
            queue.unshift(sp.rest);
          }
          continue;
        }
      }

      const carry = [];
      while (page.body.children.length > 1 && isKeepWithNext(page.body.lastElementChild)) {
        carry.unshift(page.body.lastElementChild);
        page.body.removeChild(page.body.lastElementChild);
      }
      if (page.body.childNodes.length) newPage();
      carry.forEach((c) => page.body.appendChild(c));
      page.body.appendChild(el);

      if (overflows(page.body, limit)) {
        page.body.removeChild(el);
        const sp2 = trySplit(el, page.body, limit, true);
        if (sp2) {
          if (sp2.rest) {
            newPage();
            queue.unshift(sp2.rest);
          }
          continue;
        }
        page.body.appendChild(el);
        page.sheet.classList.add('overflow');
      }
    }

    pages.forEach((p) => {
      while (p.body.lastElementChild && p.body.lastElementChild.tagName === 'HR') {
        p.body.lastElementChild.remove();
      }
    });

    const total = pages.length;
    pages.forEach((p, i) => {
      p.foot.textContent = `หน้า ${i + 1} / ${total}`;
    });
    return total;
  }

  function fitPagesToStage(wrap, scaler, stage) {
    if (!wrap || !scaler || wrap.classList.contains('hidden')) return;
    scaler.style.transform = '';
    wrap.style.height = '';
    wrap.style.width = '';
    const sheetW = scaler.firstElementChild?.offsetWidth || 0;
    if (!sheetW) return;
    const stageW = stage ? stage.clientWidth : document.documentElement.clientWidth || window.innerWidth;
    const pad = stageW <= 480 ? 12 : 24;
    const avail = Math.max(240, stageW - pad);
    const s = Math.min(1, avail / sheetW);
    if (s < 1) {
      scaler.style.transform = `scale(${s})`;
      wrap.style.width = `${Math.floor(sheetW * s)}px`;
      wrap.style.height = `${Math.ceil(scaler.offsetHeight * s)}px`;
    } else {
      wrap.style.width = `${sheetW}px`;
      wrap.style.height = 'auto';
    }
  }

  function printPaginatedSheets(orient, beforePrintCb, afterPrintCb) {
    const o = orient === 'landscape' ? 'landscape' : 'portrait';
    let styleEl = document.getElementById('dynamic-print-page-style');
    if (!styleEl) {
      styleEl = document.createElement('style');
      styleEl.id = 'dynamic-print-page-style';
      document.head.appendChild(styleEl);
    }
    const prevCss = styleEl.textContent;
    styleEl.textContent = `@page { size: A4 ${o}; margin: 0; }`;
    if (typeof beforePrintCb === 'function') beforePrintCb();
    document.body.classList.add('print-sheets');
    const restore = () => {
      document.body.classList.remove('print-sheets');
      styleEl.textContent = prevCss;
      if (typeof afterPrintCb === 'function') afterPrintCb();
      window.removeEventListener('afterprint', restore);
    };
    window.addEventListener('afterprint', restore);
    setTimeout(() => window.print(), 220);
  }

  global.SarupA4Pager = {
    paginateHtml,
    polishDocumentDom,
    fitPagesToStage,
    printPaginatedSheets,
  };
})(window);

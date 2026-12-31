// What of a page a person with a small screen can not see, reach or press. Used by the browser checks.
//
// A page that is not wider than the window can still cut things off: a parent with hidden overflow hides them, and the page says nothing.
// So every single element is measured against the window and against each parent that cuts.

export const PHONES = [{ width: 390, height: 844 }, { width: 360, height: 740 }, { width: 320, height: 640 }];

/** In the page: elements that end outside the window, are cut by a parent, can not be pressed, or are too small for a finger. */
function measure({ small }) {
  const out = [];
  const say = (e) => `${e.tagName.toLowerCase()}${e.dataset.testid ? `[${e.dataset.testid}]` : e.className && typeof e.className === 'string' ? `.${e.className.split(' ')[0]}` : ''} "${(e.getAttribute('aria-label') || e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40)}"`;
  const shown = (e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  const press = 'button, a[href], input, select, textarea, summary, [role=tab], [role=button]';
  const words = (e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
  for (const e of document.body.querySelectorAll('*')) {
    if (e.closest('svg, pre, script, style') || !shown(e) || !(e.matches(press) || words(e))) continue;
    const b = e.getBoundingClientRect();
    if (b.width < 1 || b.height < 1) continue;
    let aside = false; // inside something that a person can move sideways, such as a wide table
    let left = 0;
    let right = innerWidth;
    for (let p = e.parentElement; p; p = p.parentElement) {
      const s = getComputedStyle(p);
      if (/auto|scroll/.test(s.overflowX) && p.scrollWidth > p.clientWidth + 1) { aside = true; break; }
      if (/hidden|clip/.test(s.overflowX)) { const r = p.getBoundingClientRect(); left = Math.max(left, r.left); right = Math.min(right, r.right); }
    }
    if (!aside && (b.left < left - 1 || b.right > right + 1)) out.push(`${say(e)} is cut off: ${Math.round(b.left)} to ${Math.round(b.right)} of ${Math.round(left)} to ${Math.round(right)}`);
    if (small && e.matches(press) && !e.disabled && !(e.matches('a') && getComputedStyle(e).display === 'inline') && (b.height < small || b.width < small)) {
      const label = e.closest('label')?.getBoundingClientRect(); // the words of a box are pressed too
      if (!label || label.height < small) out.push(`${say(e)} is ${Math.round(b.width)} x ${Math.round(b.height)}, too small for a finger`);
    }
  }
  return [...new Set(out)];
}

/** In the page: controls that something else lies on, after they were scrolled into view. */
function covered() {
  const out = [];
  for (const e of document.querySelectorAll('button, a[href], input, select, textarea, summary')) {
    if (e.disabled || !e.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
    e.scrollIntoView({ block: 'center', inline: 'center' });
    const b = [...e.getClientRects()][0];
    if (!b || b.width < 1) continue;
    const at = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
    if (!at || !(e.contains(at) || at.contains(e) || at.closest('label')?.contains(e))) out.push(`"${(e.getAttribute('aria-label') || e.textContent || e.tagName).trim().slice(0, 40)}" is covered by ${at ? `${at.tagName.toLowerCase()}.${String(at.className?.baseVal ?? at.className).split(' ')[0]}` : 'the edge of the window'}`);
  }
  return out;
}

/** In the page: words that lie under something else, as the page is now. Labels that let presses through are left out: they float over a drawing. */
function hidden() {
  const out = [];
  for (const e of document.body.querySelectorAll('*')) {
    if (e.closest('svg, script, style, option') || !e.checkVisibility({ opacityProperty: true, visibilityProperty: true }) || getComputedStyle(e).pointerEvents === 'none') continue;
    for (const n of e.childNodes) {
      if (n.nodeType !== 3 || !n.textContent.trim()) continue;
      const range = document.createRange();
      range.selectNodeContents(n);
      for (const b of range.getClientRects()) {
        if (b.width < 6) continue;
        for (const x of [b.left + 3, b.right - 3]) {
          const y = b.top + b.height / 2;
          let cut = false; // scrolled out of its own parent: a person can scroll it back
          for (let p = e; p; p = p.parentElement) { const r = p.getBoundingClientRect(); if (/auto|scroll|hidden/.test(getComputedStyle(p).overflow) && (y < r.top || y > r.bottom || x < r.left || x > r.right)) cut = true; }
          const at = cut || x < 0 || y < 0 || x > innerWidth || y > innerHeight ? null : document.elementFromPoint(x, y);
          if (at && !e.contains(at) && !at.contains(e) && getComputedStyle(at).display !== 'contents') out.push(`the words "${n.textContent.trim().slice(0, 40)}" lie under ${at.tagName.toLowerCase()}.${String(at.className?.baseVal ?? at.className).split(' ')[0]} "${(at.textContent || '').trim().slice(0, 25)}"`);
        }
      }
    }
  }
  return [...new Set(out)];
}

/** Everything wrong with the page as it is now. small: the least size of a control in px. */
export async function layoutProblems(page, { small = 24, press = true } = {}) {
  const out = [...await page.evaluate(measure, { small }), ...await page.evaluate(hidden)];
  if (press) {
    await page.evaluate(() => { window.__places = [...document.querySelectorAll('*')].filter((e) => e.scrollTop || e.scrollLeft).map((e) => [e, e.scrollTop, e.scrollLeft]); });
    out.push(...await page.evaluate(covered));
    await page.evaluate(() => { for (const e of document.querySelectorAll('*')) if (e.scrollTop || e.scrollLeft) { e.scrollTop = 0; e.scrollLeft = 0; } for (const [e, t, l] of window.__places) { e.scrollTop = t; e.scrollLeft = l; } delete window.__places; });
  }
  return out;
}

/** Goes through the page with the Tab key: where the focus is not in the window or not shown. */
export async function focusProblems(page, most = 60) {
  const out = [];
  await page.evaluate(() => { document.activeElement?.blur(); window.getSelection()?.removeAllRanges(); });
  let first = null;
  for (let i = 0; i < most; i++) {
    await page.keyboard.press('Tab');
    const at = await page.evaluate(() => {
      const e = document.activeElement;
      if (!e || e === document.body) return null;
      const b = e.getBoundingClientRect();
      const s = getComputedStyle(e);
      window.__n ??= new WeakMap(); if (!window.__n.has(e)) window.__n.set(e, window.__i = (window.__i ?? 0) + 1);
      return { n: window.__n.get(e), what: (e.getAttribute('aria-label') || e.textContent || e.tagName).trim().slice(0, 40), canvas: e.tagName === 'CANVAS',
        inside: b.left >= -1 && b.right <= innerWidth + 1 && b.bottom > 0 && b.top < innerHeight, ring: parseFloat(s.outlineWidth) > 0 && s.outlineStyle !== 'none' || s.boxShadow !== 'none' };
    });
    if (!at) break;
    if (first === null) first = at.n; else if (at.n === first) break;
    if (!at.inside && !at.canvas) out.push(`the focus on "${at.what}" is outside of the window`);
    if (!at.ring && !at.canvas) out.push(`the focus on "${at.what}" is not shown`);
  }
  return out;
}

/** Every tab of a page on three phones. The page is only opened and read: the tabs are pressed, and nothing else. say(place, problem) for each. */
export async function checkPhones(browser, address, say, { shots = '', ready = '[role=tab]', settle = 1500 } = {}) {
  let looked = 0;
  for (const size of PHONES) {
    const context = await browser.newContext({ viewport: size, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
    const page = await context.newPage();
    page.setDefaultTimeout(20000);
    await page.goto(address);
    await page.locator(ready).first().waitFor();
    await page.waitForTimeout(settle * 2);
    for (const name of await page.locator('[role=tab][data-testid^="tab-"]').evaluateAll((all) => all.map((e) => e.dataset.testid))) {
      await page.getByTestId(name).click();
      await page.waitForTimeout(settle);
      if (shots) await page.screenshot({ path: `${shots}/phone-${size.width}-${name}.png` });
      const inner = await page.evaluate(() => innerWidth); // a page that is too wide makes a phone zoom out, and then everything seems to fit
      if (inner > size.width + 1) say(`${size.width}px ${name}`, `the phone shows ${inner}px instead of ${size.width}px`);
      for (const problem of [...await layoutProblems(page), ...await focusProblems(page)]) say(`${size.width}px ${name}`, problem);
      looked++;
    }
    await context.close();
  }
  return looked;
}

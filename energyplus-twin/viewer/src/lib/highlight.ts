/** Lightweight IDF / Modelica highlighters (no AGPL viewers; theme via CSS variables). */

const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');

const IDF_OBJ = /^[A-Za-z0-9:_\-]+,/;

export function highlightIdf(text: string): string {
  return text
    .split('\n')
    .map((line) => {
      const t = line.trimEnd();
      if (!t || t.startsWith('!')) return `<span class="hl-comment">${esc(line)}</span>`;
      const m = t.match(IDF_OBJ);
      if (m) {
        const head = m[0];
        const rest = line.slice(line.indexOf(head) + head.length);
        const prefix = line.slice(0, line.indexOf(head));
        return `${esc(prefix)}<span class='hl-keyword'>${esc(head)}</span>${esc(rest)}`;
      }
      return esc(line);
    })
    .join('\n');
}

const MO_KW = /\b(within|model|equation|connect|end|protected|public|annotation|extends|parameter|final|if|then|else)\b/g;

/** Escape, then highlight; span attrs use single quotes so string quoting cannot corrupt tags. */
export function highlightModelica(text: string): string {
  return text
    .split('\n')
    .map((line) => {
      const t = line.trimStart();
      if (t.startsWith('//')) return `<span class='hl-comment'>${esc(line)}</span>`;
      let out = esc(line);
      out = out.replace(/"([^"]*)"/g, "<span class='hl-string'>\"$1\"</span>");
      out = out.replace(MO_KW, "<span class='hl-keyword'>$1</span>");
      return out;
    })
    .join('\n');
}

/** Strip highlight spans (test helper; source lines are HTML-escaped first). */
export function highlightModelicaPlain(html: string): string {
  return html.replace(/<span class='[^']*'>/g, '').replace(/<\/span>/g, '');
}
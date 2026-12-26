import { useEffect, useRef } from 'react';
import Prism from 'prismjs';
import 'prismjs/components/prism-json';
import { highlightIdf, highlightModelica } from '../lib/highlight';

type Lang = 'idf' | 'modelica' | 'json' | 'plain';

export function CodePanel({ code, language = 'plain', label }: { code: string; language?: Lang; label: string }) {
  const ref = useRef<HTMLElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const text = code.length > 160000 ? `${code.slice(0, 160000)}\n… (truncated)` : code;
    if (language === 'idf') {
      el.innerHTML = highlightIdf(text);
      return;
    }
    if (language === 'modelica') {
      el.innerHTML = highlightModelica(text);
      return;
    }
    el.textContent = text;
    if (language === 'json') Prism.highlightElement(el);
  }, [code, language]);

  return (
    <section className="code-panel" aria-label={label}>
      <header className="code-panel-head"><h2>{label}</h2></header>
      <pre className="code-panel-pre">
        <code ref={ref} className={language === 'json' ? 'language-json' : undefined} />
      </pre>
    </section>
  );
}
import { useEffect, useRef } from 'react';
import Prism from 'prismjs';
import 'prismjs/components/prism-json';
import 'prismjs/themes/prism-tomorrow.css';

type Lang = 'idf' | 'modelica' | 'json' | 'plain';

const GRAMMAR: Record<Lang, string> = {
  idf: 'plain',
  modelica: 'plain',
  json: 'json',
  plain: 'plain',
};

export function CodePanel({ code, language = 'plain', label }: { code: string; language?: Lang; label: string }) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!ref.current) return;
    ref.current.textContent = code.length > 160000 ? `${code.slice(0, 160000)}\n… (truncated)` : code;
    Prism.highlightElement(ref.current);
  }, [code, language]);
  return (
    <section className="code-panel" aria-label={label}>
      <header className="code-panel-head"><h2>{label}</h2></header>
      <pre className="code-panel-pre">
        <code ref={ref} className={`language-${GRAMMAR[language]}`} />
      </pre>
    </section>
  );
}
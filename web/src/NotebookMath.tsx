import { useMemo, useState } from 'react';
import katex from 'katex';
import hljs from 'highlight.js/lib/core';
import mathematica from 'highlight.js/lib/languages/mathematica';
import python from 'highlight.js/lib/languages/python';
import 'katex/dist/katex.min.css';

hljs.registerLanguage('mathematica', mathematica);
hljs.registerLanguage('python', python);

export function MathFormula({ tex, label }: { tex: string; label?: string }) {
  const html = useMemo(() => katex.renderToString(tex, { displayMode: true, throwOnError: false, trust: false }), [tex]);
  return <div className="research-formula" aria-label={label} dangerouslySetInnerHTML={{ __html: html }} />;
}

export function SourceCode({ code, language = 'mathematica', path, first = 1, compact = false }: {
  code: string; language?: string; path?: string; first?: number; compact?: boolean;
}) {
  const html = useMemo(() => hljs.highlight(code, { language, ignoreIllegals: true }).value, [code, language]);
  const [copied, setCopied] = useState(false), [error, setError] = useState('');
  async function copy() { try { await navigator.clipboard.writeText(code); setCopied(true); setError(''); } catch { setError('可直接选择代码复制。'); } }
  return <div className={`executed-code notebook-cell ${compact ? 'key-code' : ''} language-${language}`}>
    <div className="code-toolbar"><span>{language === 'python' ? 'Python' : 'Mathematica'} · {compact ? '关键实现片段' : '原始代码'}</span><button onClick={copy}>{copied ? '已复制' : '复制'}</button></div>
    <div className="code-scroll">{!compact && <pre className="code-gutter" aria-hidden="true">{code.split('\n').map((_, i) => first + i).join('\n')}</pre>}<pre><code className="hljs" dangerouslySetInnerHTML={{ __html: html }} /></pre></div>
    {path && !compact && <details className="code-location"><summary>代码来源</summary><code>{path}</code></details>}
    {error && <p role="status">{error}</p>}
  </div>;
}

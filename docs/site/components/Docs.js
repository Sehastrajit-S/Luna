import { useRef, useState } from 'react';
import Link from 'next/link';

const calloutIcons = {
  info: <><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 7.6v.1" /></>,
  warn: <path d="M12 4L2.8 20h18.4zM12 10v4.5M12 17.4v.1" />,
  tip: <path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.6 10.8c.6.5.9 1.1.9 1.7h5.4c0-.6.3-1.2.9-1.7A6 6 0 0 0 12 3z" />,
  note: <path d="M6 3h12v18l-6-4-6 4z" />,
};

export function Callout({ type = 'info', title, children }) {
  return (
    <div className={`callout callout-${type}`}>
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{calloutIcons[type]}</svg>
      <div className="callout-body">
        {title && <strong>{title}</strong>}
        {children}
      </div>
    </div>
  );
}

export function CodeFile({ label, children }) {
  const box = useRef(null);
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(box.current.querySelector('pre').textContent); } catch { return; }
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  };
  return (
    <div className="code-file" ref={box}>
      <div className="code-file-label">
        <span>{label}</span>
        <button type="button" onClick={copy}>{copied ? 'Copied' : 'Copy'}</button>
      </div>
      {children}
    </div>
  );
}

export function Steps({ children }) {
  return <div className="doc-steps">{children}</div>;
}

export function Step({ num, title, children }) {
  return (
    <div className="doc-step">
      <div className="doc-step-num">{num}</div>
      <div className="doc-step-body">
        <h3>{title}</h3>
        {children}
      </div>
    </div>
  );
}

export function PropTable({ rows }) {
  return (
    <table className="prop-table">
      <thead>
        <tr>
          <th>Key</th>
          <th>Default</th>
          <th>Description</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.key}>
            <td>{row.key}</td>
            <td>
              {row.default ? (
                <span className="badge-def">{row.default}</span>
              ) : row.required ? (
                <span className="badge-req">required</span>
              ) : (
                <span className="badge-opt">optional</span>
              )}
            </td>
            <td>{row.desc}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function NextSteps({ items }) {
  return (
    <nav className="next-steps" aria-label="Next steps">
      {items.map((item) => (
        <Link key={item.href} href={item.href} className="next-step-card">
          <p className="next-step-label">{item.label}</p>
          <h4>{item.title}</h4>
          <p>{item.desc}</p>
        </Link>
      ))}
    </nav>
  );
}

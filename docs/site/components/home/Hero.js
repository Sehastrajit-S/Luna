import { useEffect, useState } from 'react';
import { useRouter } from 'next/router';
import DownloadButton from '../DownloadButton';
import DotField from './DotField';
import s from '../../styles/home.module.css';

const examples = ['What’s my day like?', 'Make me a water counter app', 'Plan 3 days in Lisbon', 'How’s my budget?'];

export default function Hero() {
  const router = useRouter();
  const [text, setText] = useState('');
  const [hint, setHint] = useState(examples[0]);

  // The empty box types out examples of what to ask.
  useEffect(() => {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return undefined;
    let n = 0, at = 0, timer;
    const type = () => {
      const full = examples[n];
      at += 1;
      setHint(full.slice(0, at));
      if (at < full.length) { timer = setTimeout(type, 45); return; }
      n = (n + 1) % examples.length;
      at = 0;
      timer = setTimeout(type, 2600);
    };
    timer = setTimeout(type, 1200);
    return () => clearTimeout(timer);
  }, []);

  // The question travels in this tab's storage, not in the address.
  const ask = (question) => {
    try { sessionStorage.setItem('luna-demo-ask', question); } catch { /* the demo just opens */ }
    router.push('/demo');
  };

  return (
    <section className={s.hero}>
      <DotField />
      <div className={s.heroInner}>
        <h1>The AI engine <span>you own.</span></h1>
        <p className={s.lead}>
          Luna is a free, open-source AI assistant that runs on your own computer. She talks, remembers,
          works in your apps and builds new ones when you need them.
        </p>
        <form className={s.prompt} onSubmit={(event) => { event.preventDefault(); ask(text.trim() || examples[0]); }}>
          <input value={text} onChange={(event) => setText(event.target.value)} placeholder={hint} aria-label="Ask Luna in the live demo" maxLength={300} autoComplete="off" />
          <button type="submit">Ask Luna</button>
        </form>
        <div className={s.chips}>
          {examples.map((example) => <button key={example} type="button" onClick={() => ask(example)}>{example}</button>)}
        </div>
        <p className={s.small}>Opens the live demo with sample data. Nothing to install.</p>
        <div className={s.heroActions}><DownloadButton /></div>
      </div>
    </section>
  );
}

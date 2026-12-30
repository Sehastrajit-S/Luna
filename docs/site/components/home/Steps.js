import { useEffect, useState } from 'react';
import Link from 'next/link';
import useSeen from './useSeen';
import s from '../../styles/home.module.css';

const steps = [
  { title: 'You ask', desc: 'Type, talk or attach a file.', show: '“Remind me to call Sam when I’m free tomorrow.”' },
  { title: 'Luna gathers context', desc: 'Your memory, calendar and recent activity join the question.', show: 'Tomorrow: design review 10 to 11, lunch at 12:30. Sam is your tennis partner.' },
  { title: 'The model decides', desc: 'Your local model, or the cloud one you chose, picks the next step.', show: 'Free from 3 PM. Use: create task.' },
  { title: 'She does it', desc: 'Tools run, memory updates, and she answers out loud if you like.', show: 'Done. “Call Sam” is set for tomorrow at 3 PM.' },
];

export default function Steps() {
  const [ref, seen] = useSeen(0.4);
  const [step, setStep] = useState(0);
  const [auto, setAuto] = useState(true);

  useEffect(() => {
    if (!seen || !auto || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return undefined;
    const timer = setInterval(() => setStep((n) => (n + 1) % steps.length), 3200);
    return () => clearInterval(timer);
  }, [seen, auto]);

  return (
    <section className={s.dark} aria-labelledby="how">
      <div className={s.inner} ref={ref}>
        <h2 id="how" className={s.h2}>Follow one request through Luna.</h2>
        <p className={s.sub}>Four stages. With a local model, all of them happen on your machine.</p>
        <div className={s.steps} style={{ '--done': step / (steps.length - 1) }}>
          {steps.map((item, i) => (
            <button key={item.title} type="button" aria-pressed={i === step} data-past={i <= step} onClick={() => { setAuto(false); setStep(i); }}>
              <i>{i + 1}</i><b>{item.title}</b><span>{item.desc}</span>
            </button>
          ))}
        </div>
        <p className={s.trace} key={step}>{steps[step].show}</p>
        <Link href="/workflow" className={s.textLink}>See the full workflow</Link>
      </div>
    </section>
  );
}

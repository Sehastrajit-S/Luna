import { useState } from 'react';
import Link from 'next/link';
import s from '../../styles/home.module.css';

const facts = ['Your name is Alex', 'You’re allergic to peanuts', 'You run on Saturday mornings', 'Your sister is Maya'];
function Memory() {
  const [gone, setGone] = useState([]);
  return (
    <article className={`${s.cell} ${s.wide}`}>
      <div>
        <h3>She remembers, and you’re in charge</h3>
        <p>Luna keeps the facts that matter in a database on your machine. Read them, correct them, or make her forget.</p>
        <Link href="/memory">How memory works</Link>
      </div>
      <ul className={s.facts}>
        {facts.map((fact) => (
          <li key={fact} data-gone={gone.includes(fact)}>
            <span>{fact}</span>
            <button type="button" onClick={() => setGone((g) => (g.includes(fact) ? g.filter((x) => x !== fact) : [...g, fact]))} aria-label={`${gone.includes(fact) ? 'Undo forgetting' : 'Forget'}: ${fact}`}>
              {gone.includes(fact) ? 'Undo' : 'Forget'}
            </button>
          </li>
        ))}
      </ul>
    </article>
  );
}

const skills = {
  news: ['Search recent coverage of the topic.', 'Keep stories with a date and a source.', 'Answer with the newest first.'],
  recipes: ['Find a well-rated recipe.', 'Scale it to the number of people.', 'List ingredients, then steps with times.'],
  standup: ['Read yesterday’s commits and tasks.', 'Group them by project.', 'Write three short lines.'],
};
function Skills() {
  const [name, setName] = useState('news');
  return (
    <article className={s.cell}>
      <h3>Teach a skill in plain text</h3>
      <p>A short file is enough. No Python and no restart.</p>
      <div className={s.file}>
        <div className={s.fileTabs}>
          {Object.keys(skills).map((key) => <button key={key} type="button" aria-pressed={key === name} onClick={() => setName(key)}>/{key}</button>)}
        </div>
        <ol key={name}>{skills[name].map((line, i) => <li key={line} style={{ '--i': i }}>{line}</li>)}</ol>
      </div>
      <Link href="/skills-authoring">Write your first skill</Link>
    </article>
  );
}

const plugins = [['GitHub', 'Issues and pull requests'], ['Gmail', 'Read and draft mail'], ['Spotify', 'Play and pause']];
function Plugins() {
  const [on, setOn] = useState(['GitHub']);
  return (
    <article className={s.cell}>
      <h3>Works in the apps you use</h3>
      <p>Connect what you want. Luna asks before she sends or changes anything.</p>
      <div className={s.switches}>
        {plugins.map(([name, note]) => (
          <button key={name} type="button" role="switch" aria-checked={on.includes(name)} onClick={() => setOn((o) => (o.includes(name) ? o.filter((x) => x !== name) : [...o, name]))}>
            <span><b>{name}</b><small>{note}</small></span><i />
          </button>
        ))}
      </div>
      <Link href="/integrations">See integrations</Link>
    </article>
  );
}

function Privacy() {
  const [cloud, setCloud] = useState(false);
  return (
    <article className={`${s.cell} ${s.wide}`}>
      <div>
        <h3>See exactly where your words go</h3>
        <p>Pick a local model and your chats stay on your computer. Pick a cloud model and your messages go to that provider, and nobody else.</p>
        <div className={s.segment} role="group" aria-label="Kind of model">
          <button type="button" aria-pressed={!cloud} onClick={() => setCloud(false)}>Local model</button>
          <button type="button" aria-pressed={cloud} onClick={() => setCloud(true)}>Cloud model</button>
        </div>
      </div>
      <div className={s.route} data-cloud={cloud} aria-live="polite">
        <span className={s.node}><b>Your phone</b><small>over Tailscale</small></span>
        <span className={s.wire}><i /><i /></span>
        <span className={`${s.node} ${s.home}`}><b>Your computer</b><small>{cloud ? 'Luna, memory, files' : 'Luna, memory, files and the model'}</small></span>
        <span className={`${s.wire} ${s.out}`}><i /><i /></span>
        <span className={`${s.node} ${s.provider}`}><b>Your provider</b><small>{cloud ? 'gets your messages' : 'not used'}</small></span>
      </div>
    </article>
  );
}

function Health() {
  return (
    <article className={s.cell}>
      <h3>Your health data, at home</h3>
      <p>Sleep and fitness from Fitbit, Oura, Garmin, Withings, Google Fit, Apple Health and Samsung Health, in your own database.</p>
      <svg className={s.pulse} viewBox="0 0 320 90" aria-hidden="true"><path pathLength="100" d="M0 50h70l10-14 12 14h18l9-38 14 66 11-28h26l10-12 12 12h26l9-38 14 66 11-28h48" /></svg>
      <Link href="/health">Supported devices</Link>
    </article>
  );
}

const prices = [['Costco', 21.99], ['Walmart', 23.94], ['Sam’s Club', 24.98], ['Target', 25.49], ['Safeway', 28.99]];
function Prices() {
  const [sorted, setSorted] = useState(true);
  const rows = [...prices].sort((a, b) => (sorted ? a[1] - b[1] : a[0].localeCompare(b[0])));
  return (
    <article className={s.cell}>
      <h3>One product, five stores</h3>
      <p>Luna checks Walmart, Costco, Target, Sam’s Club and Safeway for you.</p>
      <div className={s.prices}>
        {prices.map(([store, price]) => (
          <span key={store} style={{ '--row': rows.findIndex((r) => r[0] === store) }} data-best={price === 21.99}><b>{store}</b><i style={{ width: `${(price / 29) * 42}%` }} />${price}</span>
        ))}
      </div>
      <button type="button" className={s.sort} onClick={() => setSorted(!sorted)}>{sorted ? 'Sort by name' : 'Sort by price'}</button>
      <small className={s.sample}>Example prices. <Link href="/store-prices">How it works</Link></small>
    </article>
  );
}

function Voice() {
  const [talking, setTalking] = useState(false);
  return (
    <article className={s.cell}>
      <h3>Just say it</h3>
      <p>Say “Luna” or hold to talk. Speech is understood and spoken on your own machine.</p>
      <button type="button" className={s.talk} data-on={talking} onPointerDown={() => setTalking(true)} onPointerUp={() => setTalking(false)} onPointerLeave={() => setTalking(false)}
        onKeyDown={(e) => { if (e.key === ' ' || e.key === 'Enter') setTalking(true); }} onKeyUp={() => setTalking(false)} onBlur={() => setTalking(false)}>
        <span>{Array.from({ length: 21 }, (_, i) => <i key={i} style={{ '--i': i, '--h': `${20 + Math.round(Math.abs(Math.sin(i * 1.9)) * 80)}%` }} />)}</span>
        {talking ? 'Listening' : 'Hold to talk'}
      </button>
      <Link href="/voice">About voice</Link>
    </article>
  );
}

export default function Features() {
  return (
    <section className={s.light} aria-labelledby="features">
      <div className={s.inner}>
        <h2 id="features" className={s.h2}>Everything you need from an AI. None of the subscription.</h2>
        <p className={s.sub}>These cards work. Try the switches.</p>
        <div className={s.grid}>
          <Memory /><Skills /><Plugins /><Privacy /><Voice /><Prices /><Health />
        </div>
      </div>
    </section>
  );
}

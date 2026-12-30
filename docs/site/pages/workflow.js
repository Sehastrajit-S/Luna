import { useEffect, useRef, useState } from 'react';
import Head from 'next/head';
import DotField from '../components/home/DotField';
import DotObject from '../components/DotObject';
import Closing from '../components/home/Closing';
import SiteNav from '../components/SiteNav';
import SiteFooter from '../components/SiteFooter';
import { SITE_URL } from '../components/DocsLayout';
import home from '../styles/home.module.css';
import s from '../styles/workflow.module.css';

const TITLE = 'How Luna works, from your first word to the answer';
const DESCRIPTION = 'How Luna works: input, context, the model, tools, memory and privacy, step by step.';

// Examples to follow through the page.
const requests = [
  { ask: 'Move my 3 PM to Friday', context: { Calendar: 'Design review, 3 PM today', Memory: 'You keep Friday mornings free', 'This chat': 'Nothing else said yet' }, tool: 'Calendar', action: 'Move “Design review” to Friday, 10 AM', done: 'Moved to Friday, 10 AM.', fact: 'Reviews go on Friday mornings' },
  { ask: 'Plan 3 days in Lisbon', context: { Memory: 'You’re allergic to peanuts', Calendar: 'Free 14 to 17 May', 'This chat': 'Three days, no car' }, tool: 'Web search', action: 'Search the web for “Lisbon in 3 days”', done: 'Three days planned, all on foot.', fact: 'Going to Lisbon in May' },
  { ask: 'Play something calm', context: { Memory: 'You like piano in the evening', 'Your mood': 'Sounds tired', 'This chat': 'Asked by voice' }, tool: 'Spotify', action: 'Play a quiet piano playlist', done: 'Playing quiet piano.', fact: 'Piano helps you wind down' },
];

const stages = [
  { object: 'microphone', name: 'Input', title: 'You ask.', text: 'Talk, type, or let a schedule do it.', label: 'A microphone made of dots' },
  { object: 'cards', name: 'Context', title: 'Luna looks around.', text: 'She gathers what matters for this request. Leave out what you like.', label: 'Cards circling a ball, made of dots' },
  { object: 'chip', name: 'Model', title: 'The model thinks.', text: 'On your own computer, or with a cloud model you choose.', label: 'A computer chip made of dots' },
  { object: 'gear', name: 'Tools', title: 'Luna does it.', text: 'You set which tools run on their own and which ask you first.', label: 'A gear made of dots' },
  { object: 'drums', name: 'Memory', title: 'She remembers.', text: 'Useful facts are kept in a database on your computer. You can remove any of them.', label: 'Three storage drums made of dots' },
  { object: 'padlock', name: 'Privacy', title: 'It stays yours.', text: 'Everything is stored on your machine. What leaves it depends on the model you pick.', label: 'A padlock made of dots' },
];

const Choice = ({ options, value, onPick, label }) => (
  <div className={s.choice} role="group" aria-label={label}>
    {options.map((option) => <button key={option} type="button" aria-pressed={option === value} onClick={() => onPick(option)}>{option}</button>)}
  </div>
);

export default function Workflow() {
  const [stage, setStage] = useState(0);
  const [pulse, setPulse] = useState(0);
  const [picked, setPicked] = useState(0);
  const [way, setWay] = useState('Speak');
  const [left, setLeft] = useState([]);              // context left out
  const [model, setModel] = useState('Local model');
  const [answer, setAnswer] = useState('');          // to "may I?"
  const [forgotten, setForgotten] = useState(false);
  const steps = useRef([]);
  const bar = useRef(null);
  const request = requests[picked];
  const local = model === 'Local model';
  const touch = (change) => (...value) => { change(...value); setPulse((n) => n + 1); };

  useEffect(() => {
    const watcher = new IntersectionObserver((entries) => entries.forEach((entry) => {
      if (entry.isIntersecting) setStage(Number(entry.target.dataset.stage));
    }), { rootMargin: window.innerWidth > 860 ? '-50% 0px -50% 0px' : '-62% 0px -38% 0px' });
    steps.current.forEach((el) => watcher.observe(el));
    return () => watcher.disconnect();
  }, []);

  // On phones the stage names scroll sideways; keep the current one in view.
  useEffect(() => {
    const now = bar.current.children[stage];
    bar.current.scrollLeft = now.offsetLeft - bar.current.offsetLeft - (bar.current.clientWidth - now.offsetWidth) / 2;
  }, [stage]);

  const go = (n) => steps.current[n].scrollIntoView({ block: window.innerWidth > 860 ? 'center' : 'start', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
  const follow = (n) => { setPicked(n); setLeft([]); setAnswer(''); setForgotten(false); go(0); };

  const object = stage === 0 ? { Speak: 'microphone', Type: 'keyboard', Schedule: 'clock' }[way] : stage === 2 && !local ? 'cloud' : stage === 5 && !local ? 'openlock' : stages[stage].object;
  const label = { keyboard: 'A keyboard made of dots', clock: 'A clock made of dots', cloud: 'A cloud made of dots', openlock: 'An open padlock made of dots' }[object] || stages[stage].label;

  const play = [
    <>
      <p className={s.bubble} key={`${picked}${way}`} data-way={way}>
        {way === 'Speak' && <span className={s.bars} aria-hidden="true"><i /><i /><i /><i /><i /></span>}
        {way === 'Schedule' ? `Every day at 9: ${request.ask}` : request.ask}
      </p>
      <Choice label="How to ask" options={['Speak', 'Type', 'Schedule']} value={way} onPick={touch(setWay)} />
    </>,
    <div className={s.signals}>
      {Object.entries(request.context).map(([from, what]) => (
        <button key={from} type="button" role="switch" aria-checked={!left.includes(from)} onClick={() => touch(setLeft)(left.includes(from) ? left.filter((x) => x !== from) : [...left, from])}>
          <span><b>{from}</b>{what}</span><i aria-hidden="true" />
        </button>
      ))}
    </div>,
    <>
      <Choice label="Where the model runs" options={['Local model', 'Cloud model']} value={model} onPick={touch(setModel)} />
      <p className={s.result} key={model}>{local ? 'Runs on your computer. No internet needed for this part.' : 'Your message goes to the provider you picked, with your own key.'}</p>
    </>,
    <div className={s.approve} aria-live="polite">
      <small>{request.tool}</small>
      <b>{answer === 'yes' ? request.done : answer === 'no' ? 'Okay, nothing was changed.' : `${request.action}?`}</b>
      {answer
        ? <button type="button" onClick={touch(() => setAnswer(''))}>Ask me again</button>
        : <span><button type="button" className={s.yes} onClick={touch(() => setAnswer('yes'))}>Allow</button><button type="button" onClick={touch(() => setAnswer('no'))}>Not now</button></span>}
    </div>,
    <div className={s.fact} data-gone={forgotten} aria-live="polite">
      <span>{request.fact}</span>
      <button type="button" onClick={touch(() => setForgotten(!forgotten))}>{forgotten ? 'Undo' : 'Forget'}</button>
    </div>,
    <>
      <ul className={s.leaves}>
        <li><b>Memory and files</b>{local ? 'stay here' : 'kept here, used parts are sent'}</li>
        <li><b>Chats</b>{local ? 'stay here' : 'kept here, sent to your provider'}</li>
        <li><b>{request.tool}</b>{request.tool === 'Calendar' ? 'kept here' : answer === 'no' ? 'not used' : 'goes online when used'}</li>
      </ul>
      <Choice label="Where the model runs" options={['Local model', 'Cloud model']} value={model} onPick={touch(setModel)} />
    </>,
  ];

  return (
    <>
      <Head>
        <title>{TITLE}</title>
        <meta name="description" content={DESCRIPTION} />
        <link rel="canonical" href={`${SITE_URL}/workflow`} />
        <meta property="og:title" content={TITLE} />
        <meta property="og:description" content={DESCRIPTION} />
        <meta property="og:image" content={`${SITE_URL}/images/og.png`} />
        <meta name="twitter:card" content="summary_large_image" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
      </Head>

      <div className={`lp-root ${s.page}`}>
        <SiteNav />

        <section className={`${home.hero} ${s.top}`}>
          <DotField />
          <div className={home.heroInner}>
            <h1>Follow one request <span>through Luna.</span></h1>
            <p className={home.lead}>Pick one. Six stages, and every one of them can be touched.</p>
            <div className={s.requests}>
              {requests.map((r, i) => <button key={r.ask} type="button" aria-pressed={i === picked} onClick={() => follow(i)}>{r.ask}</button>)}
            </div>
          </div>
        </section>

        <section className={s.journey} aria-label="The six stages">
          <div className={s.stand}>
            <DotObject className={s.object} shape={object} label={label} pulse={pulse} />
            <nav ref={bar} className={s.dots} aria-label="Stages">
              {stages.map((st, i) => <button key={st.name} type="button" aria-current={i === stage ? 'step' : undefined} onClick={() => go(i)}>{st.name}</button>)}
            </nav>
          </div>
          <ol className={s.stages}>
            {stages.map((st, i) => (
              <li key={st.name} data-stage={i} data-on={i === stage} ref={(el) => { steps.current[i] = el; }}>
                <div className={s.step}>
                  <h2>{st.title}</h2>
                  <p>{st.text}</p>
                  <div className={s.play}>{play[i]}</div>
                </div>
              </li>
            ))}
          </ol>
        </section>

        <Closing title="Ready to run it?" href="/downloads" action="Download Luna">
          The desktop app sets itself up the first time it opens. The source is on GitHub.
        </Closing>
        <SiteFooter />
      </div>
    </>
  );
}

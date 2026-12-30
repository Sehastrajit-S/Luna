import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import LunaOrb from './home/LunaOrb';
import s from '../styles/product-show.module.css';

// Each scene plays once when its tab opens: `at(n)` is the second an element appears.
const at = (seconds) => ({ '--at': `${seconds}s` });

const Icon = ({ children }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{children}</svg>
);
const HomeIcon = () => <Icon><path d="M4 11l8-7 8 7v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z" /></Icon>;
const MoonIcon = () => <Icon><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z" /></Icon>;
const ChatIcon = () => <Icon><path d="M4 5h16v11H10l-4 4v-4H4z" /></Icon>;
const AppsIcon = () => <Icon><rect x="4" y="4" width="6.5" height="6.5" rx="1.5" /><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5" /><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5" /><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5" /></Icon>;
const GearIcon = () => <Icon><circle cx="12" cy="12" r="3" /><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1" /></Icon>;
const Check = () => <Icon><path d="M5 12.5l4.5 4.5L19 7.5" /></Icon>;

const tiles = [
  ['Workouts', <path key="p" d="M4 9v6M7 7v10M17 7v10M20 9v6M7 12h10" />],
  ['Reading list', <path key="p" d="M12 6c-2-1.5-5-2-8-1.5V18c3-.5 6 0 8 1.5 2-1.5 5-2 8-1.5V4.5c-3-.5-6 0-8 1.5zM12 6v13.5" />],
  ['Tip splitter', <path key="p" d="M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6" />],
  ['Packing list', <path key="p" d="M5 8h14v12H5zM9 8V5h6v3M9 13l2 2 4-4" />],
  ['Focus timer', <><circle key="c" cx="12" cy="13" r="7.5" /><path key="p" d="M12 9v4l2.5 2M10 2.5h4" /></>],
];
function Create() {
  return (
    <div className={s.create}>
      <div className={`${s.card} ${s.in}`} style={at(0.2)}>
        <small>What should your app do?</small>
        <p className={s.typed} style={at(0.6)}>A water counter for every day</p>
        <div className={`${s.preview} ${s.in}`} style={at(2.6)}>
          <b>Water</b>
          <strong className={s.count}><span /></strong>
          <div className={s.askButtons}><span className={`${s.pill} ${s.pressed}`} style={at(3.4)}>Add a glass</span></div>
        </div>
        <div className={`${s.askButtons} ${s.in}`} style={at(4)}><span className={`${s.pill} ${s.pressed}`} style={at(4.7)}>Save to My apps</span></div>
      </div>
      <div className={`${s.myApps} ${s.in}`} style={at(0.4)}>
        <h4>My apps</h4>
        <div>
          {tiles.map(([name, icon]) => <span key={name}><i><Icon>{icon}</Icon></i>{name}</span>)}
          <span className={s.newApp} style={at(5.2)}><i><Icon><path d="M12 3.5c3.5 4.200 5.5 7 5.5 10a5.5 5.5 0 0 1-11 0c0-3 2-5.800 5.5-10z" /></Icon></i>Water</span>
        </div>
      </div>
    </div>
  );
}

function Approve() {
  return (
    <div className={s.chat}>
      <p className={`${s.me} ${s.in}`} style={at(0.3)}>Email Maya that the draft looks good</p>
      <div className={`${s.luna} ${s.in}`} style={at(1.1)}>
        <span className={s.step}><i />Using Google · Draft to Maya</span>
        <div className={`${s.ask} ${s.in}`} style={at(1.9)}>
          <p>Send this email to Maya? “The draft looks good.”</p>
          <div className={s.askButtons}>
            <span className={`${s.pill} ${s.pressed}`} style={at(3.4)}>Approve</span>
            <span className={s.pillQuiet}>Deny</span>
          </div>
        </div>
      </div>
      <p className={`${s.luna} ${s.in}`} style={at(4.1)}><span className={s.done}><Check /></span>Sent to Maya.</p>
    </div>
  );
}

const missionSteps = [['Read your calendar', '12 events'], ['Compared free times', '3 gaps found'], ['Added “Deep work”', 'Thursday, 1 to 3 PM']];
function Mission() {
  return (
    <div className={s.chat}>
      <p className={`${s.me} ${s.in}`} style={at(0.3)}>Find a free 2-hour block this week for deep work</p>
      <div className={`${s.luna} ${s.in}`} style={at(1)}>
        <ul className={s.steps}>
          {missionSteps.map(([label, note], i) => (
            <li key={label} className={s.in} style={at(1.4 + i * 0.9)}>
              <span className={s.done}><Check /></span><b>{label}</b><small>{note}</small>
            </li>
          ))}
        </ul>
        <div className={s.track}><span /></div>
      </div>
      <p className={`${s.luna} ${s.in}`} style={at(4.4)}>Thursday, 1 to 3 PM is yours. There’s nothing on either side of it.</p>
    </div>
  );
}

function Meeting() {
  return (
    <div className={s.meeting}>
      <div className={`${s.card} ${s.recorder} ${s.in}`} style={at(0.2)}>
        <span className={s.live}><i />Recording</span>
        <div className={s.wave}>{Array.from({ length: 28 }, (_, i) => <i key={i} style={{ '--h': `${22 + Math.round(Math.abs(Math.sin(i * 1.7)) * 70)}%`, '--w': `${(i % 7) * -0.17}s` }} />)}</div>
        <p>“Let’s go with the shorter headline. Sam will send the launch list by Friday.”</p>
      </div>
      <div className={`${s.card} ${s.in}`} style={at(1.6)}>
        <h4>Launch review</h4>
        <h5>Decisions</h5>
        <p className={s.in} style={at(2.3)}>Use the shorter headline</p>
        <h5>Action items</h5>
        <p className={`${s.todo} ${s.in}`} style={at(3)}><i />Sam: send the launch list by Friday</p>
        <p className={`${s.todo} ${s.in}`} style={at(3.6)}><i />Maya: update the draft</p>
        <h5>Open questions</h5>
        <p className={s.in} style={at(4.2)}>Who tells the press?</p>
      </div>
    </div>
  );
}

const months = [['Jul', 62, 92], ['Aug', 64, 92], ['Sep', 60, 92], ['Oct', 70, 92], ['Nov', 65, 96], ['Dec', 61, 100]];
const limits = [['Groceries', '$318 of $450', 71], ['Dining', '$131 of $250', 52], ['Transport', '$64 of $120', 53]];
function Budget() {
  return (
    <div className={s.budget}>
      <div className={`${s.card} ${s.in}`} style={at(0.2)}>
        <small>December</small>
        <strong className={s.big}>$687</strong>
        <span className={s.bigLabel}>Left to spend</span>
        {limits.map(([name, note, share], i) => (
          <div key={name} className={s.limit}>
            <span>{name}<small>{note}</small></span>
            <div><i style={{ '--to': `${share}%`, ...at(0.8 + i * 0.2) }} /></div>
          </div>
        ))}
      </div>
      <div className={`${s.card} ${s.in}`} style={at(0.5)}>
        <span className={s.legend}><i />Spent<i />Income</span>
        <div className={s.bars}>
          {months.map(([name, spent, income], i) => (
            <div key={name}>
              <span><i style={{ '--to': `${spent}%`, ...at(0.8 + i * 0.12) }} /><i style={{ '--to': `${income}%`, ...at(0.9 + i * 0.12) }} /></span>
              <small>{name}</small>
            </div>
          ))}
        </div>
        <p className={`${s.toast} ${s.in}`} style={at(2.8)}><span className={s.done}><Check /></span>Added $12 for coffee, under Dining</p>
      </div>
    </div>
  );
}

function Phone() {
  return (
    <div className={s.phoneStage}>
      <div className={s.phone}>
        <LunaOrb />
        <span className={s.notch} />
        <div className={s.talkLines}>
          <p className={`${s.heard} ${s.in}`} style={at(1.1)}>What’s next today?</p>
          <p className={`${s.said} ${s.in}`} style={at(2.9)}>Design review at 3 PM. You also have two tasks due, and the first is at 5.</p>
        </div>
      </div>
    </div>
  );
}

const scenes = [
  { id: 'create', name: 'Make any app you need', line: 'Describe it in a sentence. Luna builds it, you try it, and it joins the apps you use every day.', page: 'Apps', View: Create },
  { id: 'ask', name: 'Ask, then approve', line: 'Luna does the work and checks with you before anything leaves your computer.', page: 'Chat', View: Approve },
  { id: 'missions', name: 'Hand over a goal', line: 'Give her a mission. She plans the steps, uses her tools and reports back.', page: 'Apps', View: Mission },
  { id: 'meetings', name: 'Meetings, written up', line: 'Record the room and get decisions, action items and open questions.', page: 'Apps', View: Meeting },
  { id: 'budget', name: 'Your money, in plain sight', line: 'Say what you spent. The budget keeps itself up to date.', page: 'Apps', View: Budget },
  { id: 'phone', name: 'Talk to her anywhere', line: 'The same Luna on your phone, by voice, over your own private network.', bare: true, View: Phone },
];
const rail = [['Home', HomeIcon], ['Luna', MoonIcon], ['Chat', ChatIcon], ['Apps', AppsIcon], ['Settings', GearIcon]];

export default function ProductShow() {
  const [index, setIndex] = useState(0);
  const [chosen, setChosen] = useState(false);     // a picked tab stays; it doesn't move on by itself
  const [held, setHeld] = useState(false);
  const [seen, setSeen] = useState(false);
  const [met, setMet] = useState(false);         // the first time it's on screen, the scene plays from the start
  const root = useRef(null);
  const tabs = useRef([]);
  const { id, page, bare, View } = scenes[index];

  useEffect(() => {
    const watcher = new IntersectionObserver(([entry]) => { setSeen(entry.isIntersecting); if (entry.isIntersecting) setMet(true); }, { threshold: 0.35 });
    watcher.observe(root.current);
    return () => watcher.disconnect();
  }, []);

  const playing = seen && !chosen && !held;
  const next = useCallback(() => setIndex((i) => (i + 1) % scenes.length), []);
  const pick = (i, focus) => {
    setChosen(true);
    setIndex(i);
    if (focus) tabs.current[i].focus();
  };
  const onKeyDown = (event) => {
    const to = { ArrowDown: index + 1, ArrowRight: index + 1, ArrowUp: index - 1, ArrowLeft: index - 1, Home: 0, End: scenes.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    pick((to + scenes.length) % scenes.length, true);
  };

  return (
    <div ref={root} className={s.show} onMouseEnter={() => setHeld(true)} onMouseLeave={() => setHeld(false)}>
      <div className={s.tabs} role="tablist" aria-label="What Luna does" onKeyDown={onKeyDown}>
        {scenes.map((scene, i) => (
          <button
            key={scene.id}
            ref={(el) => { tabs.current[i] = el; }}
            type="button"
            role="tab"
            id={`show-tab-${scene.id}`}
            aria-selected={i === index}
            aria-controls="show-panel"
            tabIndex={i === index ? 0 : -1}
            className={s.tab}
            onClick={() => pick(i)}
          >
            <strong>{scene.name}</strong>
            <span>{scene.line}</span>
            {i === index && !chosen && <i className={s.timer} style={{ animationPlayState: playing ? 'running' : 'paused' }} onAnimationEnd={next} />}
          </button>
        ))}
      </div>
      <div className={s.stage}>
        <div className={bare ? s.bare : s.window} role="tabpanel" id="show-panel" aria-labelledby={`show-tab-${id}`}>
          {bare ? <View key={`${id}${met}`} /> : (
            <>
              <div className={s.titlebar} aria-hidden="true"><i /><i /><i /><span>Luna</span></div>
              <div className={s.app}>
                <div className={s.rail} aria-hidden="true">
                  {rail.map(([name, Glyph]) => <span key={name} data-on={name === page}><Glyph />{name}</span>)}
                </div>
                <div className={s.screen} key={`${id}${met}`}><View /></div>
              </div>
            </>
          )}
        </div>
        <Link href="/demo" className={s.try}>Try it yourself in the live demo →</Link>
      </div>
    </div>
  );
}

import { useState } from 'react';
import s from '../../styles/home.module.css';

// The makers' own logos, in public/images/models.
const groups = [
  { label: 'Run locally', local: true, items: [['Ollama', 'ollama'], ['LM Studio', 'lmstudio'], ['llama.cpp', 'llamacpp']] },
  { label: 'Or use the cloud', items: [['Claude', 'claude'], ['Gemini', 'gemini'], ['OpenAI', 'openai'], ['Groq', 'groq'], ['Mistral', 'mistral'], ['Cohere', 'cohere'], ['NVIDIA NIM', 'nvidia'], ['OpenRouter', 'openrouter']] },
];

export default function Models() {
  const [picked, setPicked] = useState({ name: 'Ollama', file: 'ollama', local: true });
  return (
    <section className={s.dark} aria-labelledby="any-model">
      <div className={`${s.inner} ${s.models}`}>
        <div>
          <h2 id="any-model" className={s.h2}>Local LLMs or the cloud. Your choice.</h2>
          <p className={s.sub}>Run open models on your own hardware, or plug in your own API key. Any OpenAI-compatible server works too.</p>
          <div className={s.using} key={picked.file} aria-live="polite">
            <img src={`/images/models/${picked.file}.svg`} alt="" width={34} height={34} />
            <div>
              <b>Luna is using {picked.name}</b>
              <span>{picked.local ? 'Runs on your computer. Free, and works offline.' : 'Uses your own API key. The provider bills you directly.'}</span>
              <span>Same memory, same skills, same apps.</span>
            </div>
          </div>
        </div>
        <div>
          {groups.map((group) => (
            <div key={group.label} className={s.modelGroup}>
              <h3>{group.label}</h3>
              <div>
                {group.items.map(([name, file]) => (
                  <button key={name} type="button" aria-pressed={picked.file === file} onClick={() => setPicked({ name, file, local: group.local })}>
                    <span><img src={`/images/models/${file}.svg`} alt="" width={30} height={30} /></span>{name}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

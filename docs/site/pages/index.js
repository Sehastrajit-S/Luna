import Head from 'next/head';
import { SITE_URL } from '../components/DocsLayout';
import ProductShow from '../components/ProductShow';
import Hero from '../components/home/Hero';
import Features from '../components/home/Features';
import Steps from '../components/home/Steps';
import Models from '../components/home/Models';
import Download from '../components/home/Download';
import Closing from '../components/home/Closing';
import SiteNav from '../components/SiteNav';
import SiteFooter from '../components/SiteFooter';
import home from '../styles/home.module.css';

const faqs = [
  { q: 'What is Luna?',
    a: 'Luna is a free, open-source AI assistant and agent engine that you run yourself. It chats, listens, remembers, writes meeting minutes, works with your files and connects to apps like GitHub, Google Workspace and Microsoft 365. Your conversations and files stay on your own hardware.' },
  { q: 'Is Luna free?',
    a: 'Yes. Luna is MIT-licensed and free to use, modify and self-host. Local models through Ollama cost nothing to run. If you choose a cloud model such as Claude or Gemini, that provider bills you for your own API key.' },
  { q: 'Can Luna run offline, without the cloud?',
    a: 'Yes. With a local model through Ollama, chat, memory, voice transcription and meeting minutes run entirely on your computer. Features that look things up online, such as web search, news and store prices, need an internet connection.' },
  { q: 'Which AI models does Luna support?',
    a: 'Local models through Ollama, LM Studio, llama.cpp or any OpenAI-compatible server, and cloud models from Anthropic (Claude), Google (Gemini), OpenAI, Groq, Mistral, Cohere, NVIDIA NIM and OpenRouter. You can switch models at any time in Settings.' },
  { q: 'Can I use Luna on my phone?',
    a: 'Yes. Open your Luna in any phone browser, or install the Android app, and connect to the computer running it privately over Tailscale. Nothing is exposed to the public internet.' },
  { q: 'Is my data private?',
    a: 'Luna stores chats, memory and files in a database on your own machine or server, and nothing is sent to the Luna project. If you pick a cloud model, your messages go only to the provider you chose.' },
  { q: 'How is Luna different from ChatGPT?',
    a: 'You host Luna yourself, choose any model including fully local ones, and keep your data. It is open source, so you can add skills, connect tools over MCP and change how it works.' },
  { q: 'What do I need to run Luna?',
    a: 'A Windows, macOS or Linux computer. The desktop app sets itself up on first launch (no Python install needed), or you can run the server with Docker. For local models, install Ollama; a GPU speeds things up, but small models also run on a CPU.' },
];

const FAQ_JSON_LD = {
  '@context': 'https://schema.org',
  '@type': 'FAQPage',
  mainEntity: faqs.map((f) => ({
    '@type': 'Question',
    name: f.q,
    acceptedAnswer: { '@type': 'Answer', text: f.a },
  })),
};

const SEO_DESCRIPTION =
  'Luna is an open-source, self-hosted AI assistant. Run local LLMs with Ollama or use Claude, Gemini or OpenAI. Voice, memory, meeting notes, MCP and skills on desktop, web and phone, private over Tailscale.';

const SOFTWARE_JSON_LD = {
  '@context': 'https://schema.org',
  '@type': 'SoftwareApplication',
  name: 'Luna',
  description: SEO_DESCRIPTION,
  applicationCategory: 'ProductivityApplication',
  operatingSystem: 'Windows, macOS, Linux, Android, Docker',
  license: 'https://opensource.org/licenses/MIT',
  url: SITE_URL,
  downloadUrl: 'https://github.com/Sehastrajit-S/Luna/releases/latest',
  sameAs: ['https://github.com/Sehastrajit-S/Luna'],
  image: `${SITE_URL}/images/og.png`,
  offers: { '@type': 'Offer', price: '0', priceCurrency: 'USD' },
};

export default function Home() {
  return (
    <>
      <Head>
        <title>Luna: open-source, self-hosted AI assistant and agent engine</title>
        <meta name="description" content={SEO_DESCRIPTION} />
        <link rel="canonical" href={`${SITE_URL}/`} />
        <meta property="og:type" content="website" />
        <meta property="og:site_name" content="Luna" />
        <meta property="og:title" content="Luna: the open-source AI engine you own" />
        <meta property="og:description" content={SEO_DESCRIPTION} />
        <meta property="og:url" content={`${SITE_URL}/`} />
        <meta property="og:image" content={`${SITE_URL}/images/og.png`} />
        <meta property="og:image:width" content="1280" />
        <meta property="og:image:height" content="640" />
        <meta name="twitter:card" content="summary_large_image" />
        <meta name="twitter:title" content="Luna: the open-source AI engine you own" />
        <meta name="twitter:description" content={SEO_DESCRIPTION} />
        <meta name="twitter:image" content={`${SITE_URL}/images/og.png`} />
        <script
          type="application/ld+json"
          // eslint-disable-next-line react/no-danger
          dangerouslySetInnerHTML={{ __html: JSON.stringify(SOFTWARE_JSON_LD) }}
        />
        <script
          type="application/ld+json"
          // eslint-disable-next-line react/no-danger
          dangerouslySetInnerHTML={{ __html: JSON.stringify(FAQ_JSON_LD) }}
        />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
      </Head>

      <div className="lp-root">

        <SiteNav />

        <Hero />

        <section className={`${home.dark} ${home.show}`} aria-labelledby="see-it">
          <div className={home.inner}>
            <h2 id="see-it" className={home.h2}>Your AI assistant, at work.</h2>
            <p className={home.sub}>Six everyday jobs, start to finish. Pick one to watch it.</p>
            <ProductShow />
          </div>
        </section>

        <Features />
        <Steps />
        <Models />
        <Download />

        <section className={home.dark} aria-labelledby="faq">
          <div className={`${home.inner} ${home.faq}`}>
            <h2 id="faq" className={home.h2}>Questions about Luna.</h2>
            <div>
              {faqs.map((f) => (
                <details key={f.q} name="faq">
                  <summary><h3>{f.q}</h3></summary>
                  <p>{f.a}</p>
                </details>
              ))}
            </div>
          </div>
        </section>

        <Closing title="Built in the open." href="/demo" action="Try the live demo">
          Free, open source, and always will be. Inspect every line, fork it, or contribute.
        </Closing>

        <SiteFooter />

      </div>
    </>
  );
}

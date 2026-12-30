// Sample data for the demo. Everyone and everything in here is made up.
'use strict'

window.lunaDemoSeed = function () {
  const DAY = 86400000
  const now = Date.now()
  const pad = n => String(n).padStart(2, '0')
  const dayAt = (days, h = 0, m = 0) => { const d = new Date(); d.setDate(d.getDate() + days); d.setHours(h, m, 0, 0); return d }
  const local = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:00`
  const iso = d => new Date(d).toISOString()
  const ago = days => (now - days * DAY) / 1000

  // ── Tasks and projects ──
  const task = (id, title, due, extra = {}) => ({
    id, title, description: '', due_date: due ? iso(due) : null, priority: 'medium', list_name: null,
    completed: false, completed_at: null, created_at: iso(now - 3 * DAY), ...extra,
  })
  const tasks = [
    task(1, 'Send Maya the launch checklist', dayAt(0, 17), { priority: 'high', list_name: 'Work' }),
    task(2, 'Water the plants', dayAt(0, 19), { list_name: 'Home', priority: 'low' }),
    task(3, 'Book the dentist', dayAt(1, 10), { list_name: 'Home' }),
    task(4, 'Review the onboarding draft', dayAt(2, 14), { list_name: 'Work', description: 'Check the first-run screen and the empty states.' }),
    task(5, 'Renew the library card', dayAt(6, 23, 59)),
    task(6, 'Buy a birthday present for Sam', dayAt(9, 23, 59), { list_name: 'Home', priority: 'high' }),
    task(7, 'Pay the electricity bill', dayAt(-1, 12), { completed: true, completed_at: iso(now - DAY), list_name: 'Home' }),
    task(8, 'Reply to the venue', dayAt(-2, 12), { completed: true, completed_at: iso(now - 2 * DAY), list_name: 'Work' }),
  ]
  const step = (id, title, progress, extra = {}) => ({ id, title, progress, weight: 1, dueDate: null, priority: 'medium', notes: '', subtasks: [], ...extra })
  const projects = [{
    id: 'p1', title: 'Spring launch', deadline: local(dayAt(38)).slice(0, 10), archived: false, rev: 0, icon: 'layers',
    milestones: [
      { id: 'm1', title: 'Design', tasks: [step('s1', 'Landing page', 100), step('s2', 'Onboarding screens', 60), step('s3', 'App icon', 100)] },
      { id: 'm2', title: 'Build', tasks: [step('s4', 'Sign-in', 80), step('s5', 'Offline mode', 25), step('s6', 'Settings', 40)] },
      { id: 'm3', title: 'Release', tasks: [step('s7', 'Release notes', 0), step('s8', 'Support pages', 0)] },
    ],
  }]

  // ── Calendar ──
  const event = (id, title, days, h, m, minutes, location = '') => {
    const start = dayAt(days, h, m)
    return { id, title, start: local(start), end: local(new Date(+start + minutes * 60000)), location, source: 'luna' }
  }
  const events = [
    event(1, 'Team standup', 0, 9, 30, 15), event(2, 'Lunch with Sam', 0, 12, 30, 60, 'Corner Café'), event(3, 'Design review', 0, 15, 0, 45),
    event(4, 'Gym', 1, 7, 0, 60), event(5, 'Call with Maya', 1, 11, 0, 30), event(6, 'Dentist', 4, 10, 0, 45, 'Main Street Dental'),
    event(7, 'Film night', 5, 19, 30, 150), event(8, 'Launch planning', 7, 14, 0, 60), event(9, 'Team standup', -1, 9, 30, 15), event(10, 'Run by the river', -3, 8, 0, 45),
  ]

  // ── Notes ──
  const note = (id, title, body, days, pinned = false) => ({ id, title, body, pinned, updated_at: iso(now - days * DAY), created_at: iso(now - (days + 2) * DAY) })
  const notes = [
    note(1, 'Launch ideas', 'Things to try for the spring launch:\n\n- Short video of the first five minutes\n- Ask three early users for a quote\n- Post the roadmap on the blog', 0.1, true),
    note(2, 'Books to read', 'Project Hail Mary\nThe Left Hand of Darkness\nHow Buildings Learn', 1.2),
    note(3, 'Flat measurements', 'Living room wall: 3.4 m\nDesk: 140 × 70 cm\nWindow: 118 cm wide', 4),
    note(4, 'Meeting with the venue', 'Capacity 60, projector included. Deposit due two weeks before. Ask about parking.', 6),
  ]

  // ── Budget ──
  const categories = [['Groceries', 'cart', 450], ['Dining', 'dining', 200], ['Transport', 'car', 120], ['Housing', 'home', 1400], ['Bills', 'bulb', 180],
    ['Shopping', 'bag', 150], ['Health', 'health', 80], ['Entertainment', 'film', 60], ['Other', 'box', 0]].map(([name, icon, limit], i) => ({ id: i + 1, name, icon, limit }))
  const transactions = []
  const spend = (date, description, amount, category_id, kind = 'expense') => transactions.push({ id: transactions.length + 1, date, description, amount, kind, category_id, source: 'manual' })
  const monthDay = (back, d) => { const x = new Date(); x.setDate(1); x.setMonth(x.getMonth() - back); return `${x.getFullYear()}-${pad(x.getMonth() + 1)}-${pad(d)}` }
  const today = new Date().getDate()
  for (let back = 5; back >= 0; back--) {
    const wobble = 1 + ((back * 7) % 5) / 25
    const add = (d, ...rest) => { if (back || d <= today) spend(monthDay(back, d), ...rest) }
    add(1, 'Rent', 1350, 4); add(1, 'Paycheck', 3200, null, 'income'); add(3, 'Weekly shop', +(82.4 * wobble).toFixed(2), 1); add(4, 'Bus pass', 45, 3)
    add(6, 'Electricity', +(61.2 * wobble).toFixed(2), 5); add(8, 'Noodle bar', 24.5, 2); add(10, 'Weekly shop', +(76.15 * wobble).toFixed(2), 1)
    add(12, 'Cinema', 18, 8); add(14, 'Pharmacy', 13.8, 7); add(15, 'Internet', 39, 5); add(17, 'Weekly shop', +(91.05 * wobble).toFixed(2), 1)
    add(19, 'Brunch', +(32.6 * wobble).toFixed(2), 2); add(22, 'New headphones', back === 2 ? 129 : 34, 6); add(24, 'Weekly shop', 68.9, 1); add(26, 'Taxi', 16.4, 3)
  }

  // ── Memory and library ──
  const fact = (id, category, content, slot, days, extra = {}) => ({
    id, category, content, slot, source: 'You told Luna', importance: 0.6, private: false, level: 'told', waiting: null, review: null,
    conversation: null, learned: ago(days), updated: ago(days), ...extra,
  })
  const facts = [
    fact(1, 'personal', "User's name is Alex", 'name', 40, { importance: 0.9 }),
    fact(2, 'personal', 'User lives in San Francisco', 'home', 40), fact(3, 'personal', 'User works as a product designer', 'work', 38),
    fact(4, 'relationship', "User's sister is Maya", 'people', 33), fact(5, 'relationship', 'User plays tennis with Sam', 'people', 21),
    fact(6, 'health', 'User is allergic to peanuts', 'health', 30, { importance: 0.95 }), fact(7, 'preference', 'User likes spicy food', 'food', 26),
    fact(8, 'preference', 'User prefers short answers', 'interests', 19), fact(9, 'behavior', 'User usually runs on Saturday mornings', 'routines', 12, { level: 'pattern', source: 'A pattern Luna noticed in your activity' }),
    fact(10, 'goal', 'User is preparing a spring launch', 'projects', 9), fact(11, 'preference', 'User listens to jazz while working', 'music', 6, { level: 'inferred', source: 'Luna inferred it from a conversation', waiting: 'candidate' }),
    fact(12, 'preference', 'User wants to learn pottery', 'interests', 4),
  ]
  const shelves = [
    { id: 'notes', name: 'Notes', kind: 'notes', description: 'From the Notes app', builtin: true }, { id: 'work', name: 'Work', kind: 'shelf', description: 'Launch and design', builtin: false },
    { id: 'home', name: 'Home', kind: 'shelf', description: 'House and travel', builtin: false }, { id: 'general', name: 'General', kind: 'shelf', description: 'Everything else', builtin: true },
  ]
  const doc = (id, shelf_id, title, kind, days, text, used = 0) => ({
    id, shelf_id, title, source_type: 'text', source: '', mime: 'text/plain', kind, text, created: ago(days), updated: ago(days), used, last_used: used ? ago(1) : null, has_file: false,
  })
  const documents = [
    doc('d1', 'work', 'Launch plan', 'md', 12, 'The spring launch has three phases: design, build and release.\n\nThe design phase ends when the onboarding screens are approved. Maya signs off on the copy.\n\nThe release needs release notes, support pages and a short video. The announcement goes out on a Tuesday morning.', 5),
    doc('d2', 'work', 'Interview notes: five early users', 'md', 9, 'Four of five people opened the calendar first.\n\nThree people asked whether their data leaves the computer. The answer should be on the first screen.\n\nNobody found the search box without help. Move it to the top.', 3),
    doc('d3', 'work', 'Brand colours and type', 'md', 20, 'The main colour is a soft violet. Backgrounds are warm white in light mode and charcoal in dark mode.\n\nTitles use a serif face. Body text is set at 16 pixels with generous line height.', 1),
    doc('d4', 'home', 'Boiler manual, the useful parts', 'txt', 30, 'To restart the boiler, hold the reset button for five seconds.\n\nPressure should read between 1 and 1.5 bar. If it is lower, open the filling loop slowly until it reaches 1.2.\n\nService is due every autumn.', 2),
    doc('d5', 'home', 'Lisbon trip', 'md', 16, 'Four days in Lisbon in May. Stay near Graça for the views.\n\nTake the tram early, before the queues. Day trip to Sintra by train from Rossio station, about 40 minutes.\n\nPack light shoes: the hills are steep and the stones are slippery.', 4),
    doc('d6', 'general', 'How to sharpen a kitchen knife', 'txt', 25, 'Hold the blade at about 15 degrees to the stone.\n\nUse the coarse side first, ten strokes a side, then the fine side. Finish on a leather strop.'),
    doc('d7', 'general', 'Sourdough schedule', 'txt', 7, 'Feed the starter in the morning. Mix the dough in the afternoon and fold it every 30 minutes, four times.\n\nLeave it in the fridge overnight. Bake at 240 °C with steam for 20 minutes, then 25 minutes without.', 1),
  ]

  // ── Mood ──
  const mood = (id, name, intensity, cause, minutes, extra = {}) => ({
    id, mood: name, intensity, energy: 0.6, cause, feeling: null, read_by: 'model', sure: true, confidence: 0.8, words: [], felt: null, previous: 'neutral', time_mood: 'warm',
    inputs: { hour: new Date(now - minutes * 60000).getHours(), lately: 0, sleep_min: 432, todo: 3, music: '', work_ok: 2, work_failed: 0, own_errors: 0, corrected: false, thanked: false, heavier: {}, push: { [cause]: { mood: name } } },
    created_at: iso(now - minutes * 60000), ...extra,
  })
  const moods = [
    mood(5, 'curious', 0.7, 'words', 12, { feeling: 'curious', words: ['wonder', 'idea'], confidence: 0.86 }), mood(4, 'happy', 0.65, 'thanks', 95),
    mood(3, 'thoughtful', 0.5, 'correction', 60 * 5), mood(2, 'warm', 0.6, 'time', 60 * 14), mood(1, 'concerned', 0.55, 'words', 60 * 27, { feeling: 'low', words: ['tired'], confidence: 0.72 }),
  ]

  // ── Recipes (written for the demo) ──
  const recipe = (id, title, time, servings, ingredients, steps, status = 'new', cooked = 0) => ({
    id, title, time, servings, wanted_servings: null, status, step: 0, steps: steps.map(([text, minutes]) => ({ text, minutes: minutes || null })),
    ingredients: ingredients.map(text => ({ text, done: false })), timer: null, source: { how: 'luna' }, alternatives: [], cooked, updated: now / 1000,
  })
  const cookbook = {
    pancakes: recipe('', 'Fluffy pancakes', '25 min', 4, ['200 g plain flour', '2 tsp baking powder', '1 tbsp sugar', '1 egg', '250 ml milk', '30 g melted butter', 'A pinch of salt'],
      [['Whisk the flour, baking powder, sugar and salt in a bowl.'], ['Beat the egg into the milk, then stir it into the flour with the butter. Small lumps are fine.'], ['Let the batter rest.', 5], ['Heat a lightly oiled pan on medium. Pour in small rounds and cook until bubbles open on top.', 2], ['Flip and cook the other side until golden.', 1], ['Serve hot with fruit or maple syrup.']]),
    pasta: recipe('', 'Weeknight tomato pasta', '20 min', 2, ['200 g spaghetti', '2 cloves garlic, sliced', '3 tbsp olive oil', '400 g tinned tomatoes', 'A pinch of chilli flakes', 'Basil leaves', 'Salt'],
      [['Bring a large pan of salted water to the boil.', 6], ['Warm the oil on low heat and soften the garlic with the chilli. Don’t let it brown.', 2], ['Add the tomatoes and simmer.', 10], ['Cook the pasta until just firm.', 9], ['Toss the pasta in the sauce with a splash of its water, tear in the basil and serve.']]),
    curry: recipe('', 'Chickpea coconut curry', '35 min', 4, ['1 onion, chopped', '2 cloves garlic', '1 thumb of ginger, grated', '2 tbsp curry powder', '2 tins chickpeas, drained', '400 ml coconut milk', '200 g spinach', '1 lime', 'Rice, to serve'],
      [['Soften the onion in oil on medium heat.', 8], ['Stir in the garlic, ginger and curry powder until it smells toasted.', 1], ['Add the chickpeas and coconut milk and simmer.', 15], ['Fold in the spinach until it wilts.', 2], ['Squeeze in the lime, season and serve over rice.']]),
    omelette: recipe('', 'Cheese omelette', '8 min', 1, ['3 eggs', '1 tbsp butter', '30 g grated cheese', 'Chives', 'Salt and pepper'],
      [['Beat the eggs with salt and pepper.'], ['Melt the butter in a pan on medium heat until it foams.', 1], ['Pour in the eggs and draw the edges to the middle as they set.', 1], ['Scatter over the cheese and chives, fold and slide onto a plate.']]),
    soup: recipe('', 'Roast tomato soup', '55 min', 4, ['1 kg ripe tomatoes, halved', '1 onion, quartered', '4 cloves garlic', '3 tbsp olive oil', '500 ml vegetable stock', 'Salt and pepper'],
      [['Heat the oven to 200 °C.', 10], ['Toss the tomatoes, onion and garlic in the oil with salt and roast until soft and dark at the edges.', 35], ['Tip everything into a pan with the stock and simmer.', 5], ['Blend until smooth, check the seasoning and serve with bread.']]),
    cookies: recipe('', 'Chocolate chip cookies', '30 min', 16, ['120 g soft butter', '150 g brown sugar', '1 egg', '1 tsp vanilla', '180 g plain flour', '1/2 tsp baking soda', '150 g chocolate chips', 'A pinch of salt'],
      [['Heat the oven to 180 °C and line two trays.', 10], ['Beat the butter and sugar until pale, then beat in the egg and vanilla.'], ['Fold in the flour, baking soda, salt and chocolate.'], ['Space out spoonfuls on the trays and bake until the edges are golden.', 11], ['Leave them on the tray to firm up.', 5]]),
  }
  const recipes = [{ ...structuredClone(cookbook.curry), id: 'r1', cooked: 1, status: 'done' }, { ...structuredClone(cookbook.pancakes), id: 'r2' }]

  // ── Chats ──
  const chat = (id, title, days, turns, pinned = false) => ({
    id, title, pinned, updated: now - days * DAY,
    messages: turns.map(([role, content], i) => ({ role: role === 'u' ? 'user' : 'assistant', content, created_at: iso(now - days * DAY - (turns.length - i) * 40000), attachments: [] })),
  })
  const conversations = [
    chat(3, 'Planning the launch week', 0.3, [
      ['u', 'What should I do first for the launch?'],
      ['a', 'Your launch plan says the design phase ends when the onboarding screens are approved, so start there.\n\n1. Finish the **onboarding screens** (60% done)\n2. Get Maya’s sign-off on the copy\n3. Start the release notes, since nobody has picked those up yet\n\nYour onboarding review is already in Tasks for later this week.'],
    ], true),
    chat(2, 'Boiler pressure', 1.4, [
      ['u', 'The boiler pressure is at 0.8, is that ok?'],
      ['a', 'It’s a little low. Your boiler notes say it should be between **1 and 1.5 bar**. Open the filling loop slowly until it reads about 1.2, then close it.'],
    ]),
    chat(1, 'Lisbon in May', 4, [
      ['u', 'How do I get to Sintra from Lisbon?'],
      ['a', 'Take the train from **Rossio station**. It’s about 40 minutes. Go early: the palaces get busy by late morning.'],
    ]),
  ]
  const activity = {}
  for (let i = 1; i < 75; i++) { const n = [0, 4, 9, 2, 14, 6, 1, 0, 11, 3][(i * 7) % 10]; if (n) activity[local(dayAt(-i)).slice(0, 10)] = n }

  return {
    version: 1, nextId: 100,
    settings: {
      user_name: 'Alex', weather_city: 'San Francisco', weather_timezone: Intl.DateTimeFormat().resolvedOptions().timeZone, access_mode: 'local', ui_theme: 'light',
      show_personality_panel: true, llm_provider: 'ollama', ollama_model: 'qwen2.5:7b', laya_enabled: true, vision_model: 'qwen2.5vl:7b',
      ollama_base_url: 'http://127.0.0.1:11434', ollama_embed_model: 'nomic-embed-text', llm_context_window: 16384, anthropic_model: 'claude-opus-5-6',
      stt_provider: 'whisper', stt_model: 'distil-large-v3.5', tts_provider: 'local', tts_local_voice: 'af_heart',
    },
    secrets: {},
    tasks, projects, roadmaps: { done: { neetcode: ['two-sum', 'contains-duplicate', 'valid-anagram'], aws: [] }, username: '' },
    events, notes, budget: { currency: 'USD', categories, transactions },
    facts, shelves, documents, moods, recipes, cookbook,
    conversations, activeConversation: null, activity,
    mail: [
      { title: 'Maya Torres', detail: 'Launch copy, second draft', body: 'Second draft attached. The headline is shorter now. Can you check the last paragraph before Thursday?', unread: true },
      { title: 'Corner Café', detail: 'Your table for two today at 12:30', body: 'Your table for two is confirmed for 12:30.', unread: true },
      { title: 'City Library', detail: 'Your card expires next week', body: 'Your library card expires next week. Renew it online or at the desk.', unread: true },
    ],
    sent: [],
    missions: [{
      id: 'mi1', goal: 'Find a free 2-hour block this week for deep work', status: 'done', created: ago(0.8), confirm: null, error: '',
      steps: [{ label: 'Reading your calendar', state: 'ok', summary: '10 events' }, { label: 'Comparing free time', state: 'ok', summary: '' }],
      result: 'The best block is **tomorrow, 1:00 to 3:00 pm**. There’s nothing on either side of it, so you won’t have to stop early.',
    }],
    lab: [{ ref: 12, subject: 'The weather card showed yesterday’s high after midnight', status: 'Ready for review', request: false, url: '', waiting_on_you: true,
      meaning: 'The fix passed the tests. Approve it to put it live.', actions: [{ status: 'Approved', label: 'Approve and deploy' }, { status: 'Declined', label: 'Decline' }] }],
    plugins: { gmail: { installed: true, connected: true, account: 'alex@example.com', permission: 'read_write' }, github: { installed: true, connected: false }, spotify: { installed: true, connected: true, account: 'Alex' }, clearml: {} },
    music: { index: 0, playing: false, at: now, progress: 42000 },
    uploads: [], created: [
      { path: 'reports/launch-week.md', name: 'launch-week.md', folder: 'reports', modified_at: iso(now - 2 * DAY), text: '# Launch week\n\n| Day | Focus |\n|---|---|\n| Monday | Final checks |\n| Tuesday | Announcement |\n| Wednesday | Answer questions |\n| Thursday | Fixes |\n| Friday | Look back |\n' },
      { path: 'data/early-users.csv', name: 'early-users.csv', folder: 'data', modified_at: iso(now - 5 * DAY), text: 'person,opened_first,asked_about\nP1,calendar,privacy\nP2,calendar,search\nP3,chat,privacy\nP4,calendar,price\nP5,calendar,privacy\n' },
    ],
    apps: [], meetings: {},
  }
}

window.lunaDemoPlugins = [
  { id: 'github', name: 'GitHub', description: 'Read repositories, issues, and pull requests. Optionally allow issue, comment, and pull request creation.', credential_label: 'Personal access token', credential_url: 'https://github.com/settings/personal-access-tokens' },
  { id: 'spotify', name: 'Spotify', description: 'Read playback for listening activity and optionally control playback.', credential_label: 'Spotify account', credential_url: '', oauth_start: '/api/spotify/oauth/start' },
  { id: 'clearml', name: 'ClearML', description: 'See your training jobs and their progress, and get told when one finishes or fails.', credential_label: 'ClearML access key', credential_url: 'https://app.clear.ml/settings/workspace-configuration' },
  { id: 'gmail', name: 'Gmail', description: 'Read Gmail for delivery updates and optionally send mail.', credential_label: 'Google account', credential_url: '', oauth_start: '/api/integrations/workspace/google/oauth/start' },
]
// Made-up songs: the demo shows the player, it doesn't play sound.
window.lunaDemoTracks = [['Paper Lanterns', 'The Demo Trio', 214000], ['Slow Harbour', 'Night Ferry', 187000], ['Window Seat', 'The Demo Trio', 241000]]

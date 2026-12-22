# Library (knowledge base)

Luna's searchable store of things the user keeps: notes, documents, web pages, pasted text.

## Storage
- `data/knowledge.db` (SQLite): `shelves`, `documents` (full text in `body`), `chunks` (~1,400-char passages with a label such as page or heading, plus a float32 `vector`), `chunks_fts` (FTS5, porter stemming).
- Originals of uploaded files: `data/knowledge/files/<doc id><ext>`.
- Built-in shelves: Notes (kept in sync with the Notes app), Documents, Web pages, Reference. Users can add their own.

## Getting things in (`server/services/knowledge/ingest.py`)
- Files: PDF, Word, slides, spreadsheets, text, images (via the vision model).
- Web links: readable article text cut at its headings; PDF links too.
- Pasted text.
- Chat attachments (the `save_to_library` tool with no url/text).
- Notes: synced on create, edit and delete in `routers/notes.py`, and re-synced in full at startup.
- New passages are word-searchable at once. `search.embed_pending()` adds vectors in the background (`nomic-embed-text` on the PC's Ollama). If the PC is off, it retries every 10 min (`run_forever`).

## Search (`server/services/knowledge/search.py`)
- Word results (BM25) and meaning results (cosine similarity) are merged by reciprocal rank fusion, with at most 2 passages per document.
- `context_block()` runs on every chat turn. Passages go into the prompt as "## From your library" only when they clearly match:
  - similarity ≥ 0.70; or
  - similarity ≥ 0.58 and the passage shares words with the message.
  - When the user points at the library ("my notes", "the manual"), the bar is lowered.
- Live calibration: on-topic questions scored 0.68–0.79; off-topic and small talk scored 0.38–0.48.
- Grounding (`agent_loop/grounding.py`): questions like "what did my notes say…" or "check the manual…" always run `search_library` first.
- Tools:
  - `search_library(query, shelf)`: with no query, it lists what's in the library.
  - `save_to_library(url | text | attached file, title, shelf)`: an unknown shelf name creates that shelf.

## API: `/api/knowledge` (see `routers/knowledge.py`)
- Overview, shelves, documents (file, url, text, attachment), and the original file.
- `POST /search` and `POST /embed`.
- `GET /graph`: documents as nodes, linked to their 3 most similar documents (similarity ≥ 0.55, using each document's mean passage vector). Documents without vectors are chained within their shelf.

## Library UI

The [Library app](../interfaces/desktop/src/renderer/apps/library/) renders the Knowledge base and its reader. The [orb shell](../interfaces/desktop/src/renderer/orb-pages.js) mounts its sheet.
- **Default view:** the constellation fills the screen, with the input bar below.
  - Everything drawn is real data; there are no decorative points.
  - **You (innermost core):** one warm point per active memory (Luna's `facts`), from `/graph` `facts`.
    - Tapping one shows the memory phrased as "You …", where it came from (you told Luna, inferred, or a pattern), and a **Forget** button (`DELETE /api/knowledge/facts/{id}`).
    - Each memory has a trust level (`level`: told, confirmed, inferred, pattern). Memories still waiting (`waiting`: unconfirmed or candidate, see `docs/memory.md`) are drawn as hollow rings and aren't counted in "YOU · N". Their reader explains why they're waiting and has a **Yes, that's right** button (`POST /api/knowledge/facts/{id}/confirm`). Inferred memories get a **Confirm** button.
    - Library searches show matching memories under "About you".
  - **Core sphere:** one point per passage of your library, from `/graph` `points` (evenly sampled past 330). It grows as the library does; tapping a point opens its document at that passage.
  - **Nodes:** each node is a document, and lines link similar documents.
  - **Hubs:** each shelf is a soft blue hub; each reference collection is a violet hub labelled with its article count.
  - **Outer dots:** real reference articles, from `/graph` `articles` (`reference.sky_articles`), each placed around its collection hub and labelled with its title. Tapping one opens it in the reader.
    - Articles you opened recently come first and are drawn brighter. They're logged in the `reference_seen` table, newest 200 kept.
    - The rest is a daily sample from each collection, from Kiwix `/random`. It uses real page titles and skips category pages, user profiles and non-English dictionary entries.
  - **Labels:** they never overlap.
  - **Interaction:** drag to turn (with momentum); tap a document, article or passage to open it, a shelf hub to list that shelf, or a collection hub to search just that collection.
  - **Performance:** plain canvas, about 50 fps on the OPPO.
- **The bar:** typing searches, and pasting a link saves it. **+** opens a menu: upload files, save a link, write text, new shelf, all documents.
- **Panel:** search results and shelf lists rise in a panel above the bar, and the sphere glides above it.
- **Reader:** opening a document shows a reader that pauses the animation and jumps to the matched passage.
- **Back** (or ✕) closes, in this order: menu → reader → results → shelf panel.

## Reference collections (Kiwix)
Large offline knowledge that is too big to embed whole. It's served by Kiwix on the server and searched on demand.
- **Server setup** (`/srv/kiwix`):
  - `compose.yaml`: the `kiwix` container on `127.0.0.1:8098`.
  - Most files are stored in the `kiwix_zim` Docker volume, inside `docker.img`. Wiktionary sits on the data drive in `./zim`, served from `/data/drive`, which keeps room in Docker's space for deploys.
  - `download-zims.sh <path under download.kiwix.org/zim/>…`: resumable downloads, each checked against its SHA-256. Run `docker compose restart` after adding a collection.
  - `watch-new.sh` restarts Kiwix as each download finishes.
- **Collections:**

  | Collection | Topic |
  |---|---|
  | Wikipedia, full English, text only (49 GB) | general |
  | WikiMed | health |
  | iFixit, Home Improvement Q&A | repair |
  | Wikibooks | textbooks |
  | Wikivoyage | travel |
  | Cooking Stack Exchange | cooking |
  | Arch Wiki, Ask Ubuntu, Unix & Linux Q&A | linux |
  | Super User | computers |
  | Wiktionary | dictionary |
  | DevDocs: Python, JavaScript, HTML, CSS, DOM, Bash, Git, Docker, React, Node, TypeScript, SQLite, PostgreSQL | code |

  The DevDocs collections show as one "Dev Docs" hub (`reference.grouped`); searching with collection `code` covers all of them.

  Topic names are set in `knowledge/reference.py`, in `ABOUT`.
- **How a search runs** (`reference.search`):
  1. Kiwix full-text search in each collection, using the question's key words. Translated duplicate pages are dropped.
  2. Candidate articles (title + snippet) are re-ranked by embedding.
  3. The top 3 articles are opened and cut into passages; the 24 with the most word overlap are embedded, and the best are returned.
     - Only the 40 candidates with the most word matches are re-ranked.
     - Passages start at a sentence boundary, with footnote marks removed.
  4. Typical time: about 5–6 s, mostly embedding on the PC.
- **Tool:** `reference_search(query, collection)` is always offered. Questions about health, repairs, travel safety, Linux, PC problems and word origins run it before the model answers (`agent_loop/grounding.py`, `_REF_TOPICS`), in the matching collection.
- **API:**
  - `GET /api/knowledge/reference`: the collections.
  - `POST /api/knowledge/reference/search`
  - `GET /api/knowledge/reference/article?path=`: an article for the reader.
  - `/graph` also returns `collections`.
- **UI:**
  - Collections show as violet outer hubs, labelled with their article counts.
  - Tapping a hub limits search to that collection.
  - Searches in the bar return "Your library" results, then "Reference" results; reference articles open in the reader.

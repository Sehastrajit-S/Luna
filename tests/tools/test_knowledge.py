"""The library (knowledge base): storing, word + meaning search, chat context, tools, notes sync, API."""
import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from server.services.knowledge import ingest, search, store


def run(coro):
    return asyncio.run(coro)


# A tiny fake embedding model: each topic word is one axis, so cosine = topic overlap.
AXES = ["wifi", "router", "password", "network", "boiler", "pressure", "heating", "bar", "passport", "visa", "travel"]


def fake_vector(text: str) -> list[float]:
    low = text.lower()
    v = [float(w in low) for w in AXES] + [0.05]
    return v


async def fake_embed(texts, *, quick):
    return [fake_vector(t) for t in texts]


async def no_embed(texts, *, quick):
    return None


ROUTER_NOTE = ("Home wifi: the router is the TP-Link in the hallway. Network name LUNA-5G, password is on the "
               "sticker under the router. Restart the router by holding reset for 10 seconds.")
BOILER = ("Boiler manual. Normal pressure is 1 to 1.5 bar when the heating is off. If the pressure drops below "
          "1 bar, open the filling loop until the gauge shows 1.2 bar, then close it.")
PASSPORT = "Passport renewal: book an appointment, bring two photos and the old passport. Visa for travel takes 3 weeks."


class LibraryCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.use_path(Path(self.tmp.name) / "knowledge.db")
        self.patches = [mock.patch.object(ingest, "_kick", lambda: None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        store.use_path(Path(self.tmp.name) / "closed.db")       # closes the connection so the folder can go
        self.tmp.cleanup()

    def fill(self, embed=True):
        a = ingest.add_text(ROUTER_NOTE, "Router setup", "documents")
        b = store.add_document(shelf_id="reference", title="Boiler manual", sections=[("p. 4", BOILER)],
                               source_type="file", source="boiler.pdf", kind="pdf", pages=12)
        c = ingest.add_text(PASSPORT, "Passport", "documents")
        if embed:
            with mock.patch.object(search, "_embed", fake_embed):
                run(search.embed_pending())
        return a, b, c


class StoreTests(LibraryCase):
    def test_builtin_shelves_and_custom_shelf(self):
        names = [s["name"] for s in store.shelves()]
        self.assertEqual(names[:4], ["Notes", "Documents", "Web pages", "Reference"])
        made = store.create_shelf("Recipe books")
        self.assertEqual(made["id"], "recipe-books")
        self.assertEqual(store.create_shelf("recipe books")["id"], "recipe-books")      # same name → same shelf
        self.assertEqual(store.resolve_shelf("my recipe books"), "recipe-books")
        with self.assertRaises(store.NotFound):
            store.resolve_shelf("garden")
        with self.assertRaises(ValueError):
            store.delete_shelf("notes")

    def test_add_dedupes_and_deletes(self):
        a = ingest.add_text(ROUTER_NOTE, "Router setup")
        self.assertFalse(a["duplicate"])
        self.assertGreaterEqual(a["chunks"], 1)
        again = ingest.add_text(ROUTER_NOTE, "Router setup")
        self.assertTrue(again["duplicate"])
        self.assertEqual(again["id"], a["id"])
        self.assertEqual(store.stats()["documents"], 1)
        store.delete_document(a["id"])
        self.assertEqual(store.stats(), {"documents": 0, "passages": 0, "waiting": 0, "chars": 0})
        self.assertEqual(store.keyword_search("router"), [])

    def test_long_text_is_cut_into_labelled_passages(self):
        pages = [(f"p. {i}", "The quick brown fox jumps over the lazy dog. " * 60 + ("A zebra appears." if i == 3 else ""))
                 for i in range(1, 4)]
        doc = store.add_document(shelf_id="documents", title="Long", sections=pages, source_type="file", kind="pdf")
        self.assertGreater(doc["chunks"], 3)
        hit = store.keyword_search("zebra")[0]
        self.assertEqual(store.chunks_by_id([hit[0]])[hit[0]]["label"], "p. 3")

    def test_removing_a_shelf_moves_its_documents(self):
        sid = store.create_shelf("Work")["id"]
        doc = ingest.add_text(PASSPORT, "Passport", sid)
        self.assertEqual(store.delete_shelf(sid), 1)
        self.assertEqual(store.get_document(doc["id"])["shelf_id"], "documents")

    def test_word_search_stems_and_filters_by_shelf(self):
        self.fill(embed=False)
        ids = [cid for cid, _r, _n in store.keyword_search("restarting routers")]
        self.assertTrue(ids)
        self.assertEqual(store.chunks_by_id(ids)[ids[0]]["title"], "Router setup")
        self.assertEqual(store.keyword_search("router", shelf_id="reference"), [])


class SearchTests(LibraryCase):
    def test_meaning_and_words_are_ranked_together(self):
        self.fill()
        self.assertEqual(store.stats()["waiting"], 0)
        with mock.patch.object(search, "_embed", fake_embed):
            hits = run(search.search("what pressure should the boiler be"))
        self.assertEqual(hits[0]["title"], "Boiler manual")
        self.assertEqual(hits[0]["label"], "p. 4")
        self.assertTrue(hits[0]["semantic"])
        self.assertGreater(hits[0]["cos"], 0.7)

    def test_graph_links_similar_documents(self):
        a, b, c = self.fill()
        d = ingest.add_text("Boiler service: check the pressure gauge and bleed the heating radiators.", "Boiler service")
        with mock.patch.object(search, "_embed", fake_embed):
            run(search.embed_pending())
        g = store.graph()
        self.assertEqual(len(g["nodes"]), 4)
        pairs = {frozenset((e["a"], e["b"])) for e in g["edges"]}
        self.assertIn(frozenset((b["id"], d["id"])), pairs)                # both about the boiler
        self.assertNotIn(frozenset((b["id"], c["id"])), pairs)             # boiler vs passport
        self.assertEqual(g["stats"]["documents"], 4)
        # The core: one point per passage, each pointing back at its document and the passage's opening words.
        self.assertEqual(len(g["points"]), g["stats"]["passages"])
        self.assertEqual({p["doc_id"] for p in g["points"]}, {a["id"], b["id"], c["id"], d["id"]})
        self.assertTrue(all(p["mark"] for p in g["points"]))
        self.assertEqual(len(store.passage_points(limit=2)), 2)

    def test_works_by_words_when_the_embedding_model_is_away(self):
        self.fill(embed=False)
        with mock.patch.object(search, "_embed", no_embed):
            hits = run(search.search("boiler pressure"))
        self.assertEqual(hits[0]["title"], "Boiler manual")
        self.assertFalse(hits[0]["semantic"])
        self.assertEqual(store.stats()["waiting"], 3)

    def test_embedding_stops_when_model_fails_and_resumes_later(self):
        self.fill(embed=False)
        with mock.patch.object(search, "_embed", no_embed):
            self.assertEqual(run(search.embed_pending()), 0)
        with mock.patch.object(search, "_embed", fake_embed):
            self.assertEqual(run(search.embed_pending()), 3)
        self.assertEqual(store.stats()["waiting"], 0)

    def test_context_block_only_when_it_clearly_answers(self):
        self.fill()
        with mock.patch.object(search, "_embed", fake_embed):
            block = run(search.context_block("what's the wifi password and network name?"))
            self.assertIn("## From your library", block)
            self.assertIn('"Router setup" (Documents)', block)
            self.assertNotIn("Boiler", block)
            self.assertEqual(run(search.context_block("tell me a joke about cats please")), "")
            self.assertEqual(run(search.context_block("hi")), "")
        self.assertEqual(store.get_document(store.documents(q="Router")[0]["id"])["used"], 1)

    def test_context_block_without_vectors_needs_a_clear_ask(self):
        self.fill(embed=False)
        with mock.patch.object(search, "_embed", no_embed):
            self.assertEqual(run(search.context_block("the pressure was high today at work")), "")
            block = run(search.context_block("what does my manual say about boiler pressure?"))
        self.assertIn("Boiler manual", block)

    def test_empty_library_adds_nothing(self):
        with mock.patch.object(search, "_embed", fake_embed):
            self.assertEqual(run(search.context_block("what did my notes say about the router?")), "")


class ToolTests(LibraryCase):
    def test_search_tool_cites_and_lists(self):
        self.fill()
        with mock.patch.object(search, "_embed", fake_embed):
            out = run(search.tool_search({"query": "boiler pressure"}))
            self.assertIn('[1] "Boiler manual" (Reference, p. 4)', out)
            listing = run(search.tool_search({"query": ""}))
            self.assertIn("Library: 3 documents", listing)
            self.assertIn("Reference (1)", listing)
            self.assertIn("No shelf called 'garden'", run(search.tool_search({"query": "x", "shelf": "garden"})))

    def test_save_tool_text_new_shelf_and_attachment(self):
        out = run(search.tool_save({"text": PASSPORT, "title": "Passport steps", "shelf": "Travel"}))
        self.assertIn('Saved "Passport steps" to the library on Travel', out)
        self.assertIn("already in the library", run(search.tool_save({"text": PASSPORT, "title": "Passport steps", "shelf": "Travel"})))
        self.assertIn("attach the file", run(search.tool_save({}, None, None)))
        att = SimpleNamespace(id="a" * 32, filename="lease_2026.pdf", mime_type="application/pdf", kind="pdf", page_count=2)
        from server.services.files.extract import ExtractedFile, Section
        extracted = ExtractedFile(kind="pdf", mime_type="application/pdf", sections=[Section("p. 1", "Rent is due on the 1st.")])
        with mock.patch.object(search, "_latest_attachment", lambda db, cid: att), \
                mock.patch("server.services.files.service.load_extracted", lambda aid: extracted), \
                mock.patch("server.services.files.service.original_path", lambda a: Path(self.tmp.name) / "missing.pdf"):
            out = run(search.tool_save({}, object(), 7))
        self.assertIn('Saved "lease 2026" to the library on Documents (1 passages, 2 pages)', out)

    def test_web_page_keeps_the_article_not_the_menus(self):
        html = """<html><head><title>Fix a leaky tap | DIY</title></head><body>
            <nav><a>Home</a><a>Shop</a></nav><header>Subscribe now</header>
            <article><h1>Fix a leaky tap</h1><p>Turn off the water supply under the sink.</p>
            <h2>Replace the washer</h2><ul><li>Unscrew the handle</li><li>Swap the rubber washer</li></ul></article>
            <footer>Cookie policy</footer></body></html>"""
        title, sections = ingest.readable_html(html)
        self.assertEqual(title, "Fix a leaky tap | DIY")
        labels = [label for label, _ in sections]
        self.assertIn("Replace the washer", labels)
        text = " ".join(t for _, t in sections)
        self.assertIn("- Swap the rubber washer", text)
        self.assertNotIn("Cookie", text)
        self.assertNotIn("Subscribe", text)


class NotesSyncTests(LibraryCase):
    def test_notes_follow_the_notes_app(self):
        n = SimpleNamespace(id=5, title="", body="Gate code\n4821#")
        doc = ingest.sync_note(n)
        self.assertEqual((doc["shelf_id"], doc["title"]), ("notes", "Gate code"))
        self.assertTrue(ingest.sync_note(n)["duplicate"])                          # unchanged: nothing re-indexed
        n.body = "Gate code\n9930#"
        edited = ingest.sync_note(n)
        self.assertFalse(edited["duplicate"])
        self.assertEqual(store.stats()["documents"], 1)
        self.assertTrue(store.keyword_search("9930"))
        self.assertFalse(store.keyword_search("4821"))
        ingest.remove_note(5)
        self.assertEqual(store.stats()["documents"], 0)

    def test_startup_sync_removes_deleted_notes(self):
        ingest.sync_note(SimpleNamespace(id=1, title="Keep", body="keep me"))
        ingest.sync_note(SimpleNamespace(id=2, title="Gone", body="deleted while Luna was off"))
        query = mock.Mock()
        query.all.return_value = [SimpleNamespace(id=1, title="Keep", body="keep me")]
        fake_db = mock.Mock()
        fake_db.query.return_value = query
        ingest.sync_all_notes(fake_db)
        self.assertEqual([d["title"] for d in store.documents()], ["Keep"])


class RoutingTests(unittest.TestCase):
    def test_library_questions_search_first_and_saves_do_not(self):
        from server.services.agent_loop.grounding import required_calls
        calls = required_calls("what did my notes say about the gate code?")
        self.assertEqual(calls[0][0], "search_library")
        self.assertEqual(required_calls("check the manual for the boiler pressure")[0][0], "search_library")
        self.assertNotIn("search_library", [c for c, _ in required_calls("save this to my notes")])
        self.assertNotIn("search_library", [c for c, _ in required_calls("what's the weather like")])

    def test_tool_selection_offers_library_tools(self):
        from server.services.agent_loop.tool_selection import select_tools
        self.assertIn("search_library", select_tools("what's in my notes about the trip"))
        self.assertIn("save_to_library", select_tools("save this pdf to my library"))


def self_reference():
    from server.services.knowledge import reference
    return reference


class ApiTests(LibraryCase):
    def test_graph_shows_what_luna_remembers_and_forget_works(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from sqlalchemy import create_engine
        from sqlalchemy.pool import StaticPool
        from sqlalchemy.orm import sessionmaker
        from server.models.database import Base, Fact, get_db
        from server.routers.knowledge import router

        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        Session = sessionmaker(bind=engine)
        db = Session()
        db.add_all([Fact(category="personal", content="User's name is Alex", source="explicit", importance=0.95, is_active=True),
                    Fact(category="preference", content="User wants white noise to sleep", source="inferred", is_active=True),
                    Fact(category="health", content="User is allergic to cashews", is_active=False),
                    Fact(category="goal", content="Old goal", is_active=True, expires_at=datetime.utcnow() - timedelta(days=1))])
        db.commit()
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = lambda: Session()
        client = TestClient(app)
        with mock.patch.object(self_reference(), "collections", lambda force=False: asyncio.sleep(0, result=[])), \
             mock.patch.object(self_reference(), "sky_articles", lambda: asyncio.sleep(0, result=[])):
            facts = client.get("/api/knowledge/graph").json()["facts"]
            self.assertEqual([f["content"] for f in facts], ["User's name is Alex", "User wants white noise to sleep"])
            self.assertEqual(facts[0]["source"], "You told Luna")
            self.assertEqual(client.delete(f"/api/knowledge/facts/{facts[1]['id']}").status_code, 200)
            self.assertEqual([f["content"] for f in client.get("/api/knowledge/graph").json()["facts"]], ["User's name is Alex"])
        self.assertEqual(client.delete("/api/knowledge/facts/999").status_code, 404)

    def test_api_round_trip(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from server.routers.knowledge import router

        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)
        r = client.post("/api/knowledge/documents/text", json={"text": BOILER, "title": "Boiler", "shelf": "Reference"})
        self.assertEqual(r.status_code, 201, r.text)
        doc_id = r.json()["id"]
        r = client.post("/api/knowledge/documents/file", files={"files": ("wifi.txt", ROUTER_NOTE.encode(), "text/plain")},
                        data={"shelf": "documents"})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(r.json()["documents"][0]["title"], "wifi")
        file_doc = r.json()["documents"][0]["id"]
        self.assertEqual(client.get(f"/api/knowledge/documents/{file_doc}/file").content, ROUTER_NOTE.encode())
        over = client.get("/api/knowledge").json()
        self.assertEqual(over["stats"]["documents"], 2)
        self.assertEqual({s["id"]: s["documents"] for s in over["shelves"]}["reference"], 1)
        with mock.patch.object(search, "_embed", no_embed):
            hits = client.post("/api/knowledge/search", json={"query": "boiler pressure"}).json()["hits"]
        self.assertEqual(hits[0]["doc_id"], doc_id)
        self.assertEqual(client.patch(f"/api/knowledge/documents/{doc_id}", json={"shelf": "documents"}).json()["shelf_id"], "documents")
        self.assertIn("bar", client.get(f"/api/knowledge/documents/{doc_id}").json()["text"])
        self.assertEqual(client.post("/api/knowledge/documents/text", json={"text": " ", "title": "x"}).status_code, 400)
        self.assertEqual(client.post("/api/knowledge/documents/file", files={"files": ("x.exe", b"MZ", "application/octet-stream")}).status_code, 400)
        self.assertEqual(client.delete(f"/api/knowledge/documents/{doc_id}").json(), {"ok": True})
        self.assertEqual(client.get(f"/api/knowledge/documents/{doc_id}").status_code, 404)


if __name__ == "__main__":
    unittest.main()


# ── Reference collections (Kiwix) ─────────────────────────────────────────────

CATALOG = b"""<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>ArchWiki</title><name>archlinux_en_all</name><summary>Arch Linux documentation</summary>
<articleCount>16485</articleCount><link type="text/html" href="/content/archlinux_en_all_maxi_2026-10" /></entry>
<entry><title>Wikipedia</title><name>wikipedia_en_medicine</name><summary>Medicine</summary>
<articleCount>70000</articleCount><link type="text/html" href="/content/wikipedia_en_medicine_nopic_2026-10" /></entry>
</feed>"""


def rss(items):
    body = "".join(f"<item><title>{t}</title><link>{link}</link><description>{d}</description></item>" for t, link, d in items)
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>{body}</channel></rss>'.encode()


ARTICLE = b"""<html><head><title>NetworkManager</title></head><body><div id="content"><h1>NetworkManager</h1>
<p>NetworkManager is a program for providing detection and configuration for systems to automatically connect to networks.</p>
<h2>Connect to a wifi network</h2><p>List nearby wifi networks with nmcli device wifi list, then connect with
nmcli device wifi connect SSID password your_password. The wifi connection is remembered for next time.</p>
<h2>History</h2><p>It was started by Red Hat in 2004 and is written in C. Many distributions ship it by default.</p></div></body></html>"""


def kiwix_handler(request):
    import httpx
    path = request.url.path
    if path == "/catalog/v2/entries":
        return httpx.Response(200, content=CATALOG)
    if path == "/search":
        if request.url.params["books.name"] == "archlinux_en_all_maxi_2026-10":
            return httpx.Response(200, content=rss([
                ("NetworkManager (Français)", "/content/archlinux_en_all_maxi_2026-10/NetworkManager_(Fran%C3%A7ais)", "wifi"),
                ("NetworkManager", "/content/archlinux_en_all_maxi_2026-10/NetworkManager", "connect to a <b>wifi</b> network")]))
        return httpx.Response(200, content=rss([("Influenza", "/content/wikipedia_en_medicine_nopic_2026-10/Influenza", "a virus")]))
    if path == "/random":
        book = request.url.params["content"]
        n = _random_count[book] = _random_count.get(book, 0) + 1
        return httpx.Response(302, headers={"location": f"http://127.0.0.1:8098/content/{book}/Article_{n % 3}"})
    if "/Article_" in path:
        n = path.rsplit("_", 1)[-1]
        title = "Category:Stubs" if n == "2" else f"Article {n}"           # housekeeping pages are skipped
        return httpx.Response(200, content=f"<html><head><title>{title}</title></head><body><p>x</p></body></html>".encode())
    if path.startswith("/content/"):
        return httpx.Response(200, content=ARTICLE if "NetworkManager" in path else b"<html><body><p>" + b"Flu is a virus. " * 20 + b"</p></body></html>")
    return httpx.Response(404)


_random_count: dict = {}


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        import httpx
        from server.services.knowledge import reference
        self.reference = reference
        reference._cache.update(at=0.0, books=[])
        real = httpx.AsyncClient
        self.patch = mock.patch.object(httpx, "AsyncClient",
                                       lambda *a, **kw: real(*a, **{**kw, "transport": httpx.MockTransport(kiwix_handler)}))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.reference._cache.update(at=0.0, books=[])

    def test_collections_are_named_for_what_they_hold(self):
        books = run(self.reference.collections())
        self.assertEqual([(b["title"], b["topic"]) for b in books], [("WikiMed", "health"), ("Arch Wiki", "linux")])
        self.assertEqual(books[1]["book"], "archlinux_en_all_maxi_2026-10")
        self.assertEqual([b["title"] for b in self.reference.pick(books, "linux")], ["Arch Wiki"])
        self.assertEqual([b["title"] for b in self.reference.pick(books, "medical")], ["WikiMed"])

    def test_search_returns_the_matching_passage_and_skips_translations(self):
        with mock.patch.object(search, "_embed", fake_embed):
            hits = run(self.reference.search("how do I connect to wifi with networkmanager", "linux"))
        self.assertTrue(hits)
        self.assertEqual(hits[0]["title"], "NetworkManager")
        self.assertEqual(hits[0]["label"], "Connect to a wifi network")
        self.assertNotIn("Français", " ".join(h["title"] for h in hits))

    def test_tool_cites_and_falls_back_without_kiwix(self):
        with mock.patch.object(search, "_embed", no_embed):
            out = run(self.reference.tool_search({"query": "connect wifi networkmanager", "collection": "linux"}))
        self.assertIn('Arch Wiki: "NetworkManager"', out)
        self.reference._cache.update(at=0.0, books=[])
        with mock.patch.object(self.reference, "collections", lambda force=False: asyncio.sleep(0, result=[])):
            self.assertIn("aren't available", run(self.reference.tool_search({"query": "x"})))

    def test_the_sky_shows_real_articles_recent_first(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        try:
            store.use_path(Path(tmp.name) / "knowledge.db")
            self.reference._samples.update(at=0.0, articles=[])
            store.note_reference_seen("/content/wikipedia_en_medicine_nopic_2026-10/Influenza", "Influenza",
                                      "wikipedia_en_medicine_nopic_2026-10")
            arts = run(self.reference.sky_articles())
            self.assertEqual(arts[0], {"path": "/content/wikipedia_en_medicine_nopic_2026-10/Influenza", "title": "Influenza",
                                       "hub": "wikipedia_en_medicine_nopic_2026-10", "recent": True})
            sampled = arts[1:]
            self.assertTrue(sampled)
            self.assertEqual(len({a["path"] for a in sampled}), len(sampled))          # no repeats
            self.assertTrue(all(a["title"].startswith("Article ") for a in sampled))   # titles from the real paths
            self.assertEqual({a["hub"] for a in sampled}, {"wikipedia_en_medicine_nopic_2026-10", "archlinux_en_all_maxi_2026-10"})
        finally:
            store.use_path(Path(tmp.name) / "closed.db")
            tmp.cleanup()
            self.reference._samples.update(at=0.0, articles=[])

    def test_passages_start_at_a_sentence_without_footnote_marks(self):
        self.assertEqual(self.reference._tidy("is safe in children.[ 50 ] It works[citation needed]."), "is safe in children. It works.")
        self.assertEqual(self.reference._from_sentence("s, this rate being similar. Due to the absence of studies"),
                         "Due to the absence of studies")
        self.assertEqual(self.reference._from_sentence("Ibuprofen is safe."), "Ibuprofen is safe.")

    def test_readable_html_has_no_space_before_punctuation(self):
        from server.services.knowledge.ingest import readable_html
        html = "<html><body><main><h2>Overdose</h2><p>nausea, <a>vomiting</a> , and <a>drowsiness</a> ( <a>rare</a> ).<sup>[ 51 ]</sup>" + " filler" * 40 + "</p></main></body></html>"
        _title, sections = readable_html(html)
        text = sections[0][1]
        self.assertIn("vomiting, and drowsiness (rare).", text)
        self.assertNotIn("[", self.reference._tidy(text))

    def test_programming_docs_show_as_one_hub_and_search_as_code(self):
        docs = [{"book": "archlinux_x", "title": "Arch Wiki", "topic": "linux", "articles": 16000},
                 {"book": "devdocs_en_python_2026-10", "title": "Python docs", "topic": "code", "articles": 900},
                 {"book": "devdocs_en_git_2026-10", "title": "Git docs", "topic": "code", "articles": 300}]
        hubs = self.reference.grouped(docs)
        self.assertEqual([h["title"] for h in hubs], ["Arch Wiki", "Dev Docs"])
        self.assertEqual(hubs[1]["articles"], 1200)
        self.assertIn("Git, Python", hubs[1]["description"])
        self.assertEqual([b["book"] for b in self.reference.pick(docs, "code")], ["devdocs_en_python_2026-10", "devdocs_en_git_2026-10"])
        self.assertEqual(self.reference._about("devdocs_en_javascript_2026-10")[0], "JavaScript docs")
        self.assertEqual(self.reference._about("superuser.com_en_all_2026-10")[1], "computers")

    def test_health_repair_travel_linux_questions_look_it_up_first(self):
        from server.services.agent_loop.grounding import required_calls
        cases = {"what's a normal dose of ibuprofen for an adult?": "medical",
                 "how do I fix a cracked phone screen?": "repair",
                 "my dishwasher is leaking, what should I check": "repair",
                 "is it safe to drink tap water in Mexico City?": "travel",
                 "how do I restart networkmanager with systemctl?": "linux",
                 "my laptop keeps getting a blue screen, what does it mean?": "computers",
                 "what is the etymology of the word salary?": "dictionary"}
        for message, topic in cases.items():
            calls = required_calls(message)
            self.assertEqual(calls and calls[0], ("reference_search", {"query": message, "collection": topic}), message)
        for message in ("fix the bug in my parser", "tell me a joke", "I fixed the boiler yesterday.", "what's the weather today?",
                        "do I have any food allergies?", "what am I allergic to?", "what medications do I take?"):
            self.assertNotIn("reference_search", [c for c, _ in required_calls(message)], message)

    def test_reference_search_is_always_offered(self):
        from server.services.agent_loop.tool_selection import select_tools
        self.assertIn("reference_search", select_tools("how does a heat pump work"))

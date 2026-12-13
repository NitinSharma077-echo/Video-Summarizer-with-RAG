import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import chromadb
from fastapi.testclient import TestClient
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.runnables import RunnableLambda

import main
from config import vector_store
from utils import audio_processor


class AnalysisWorkflowTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.api = stack.enter_context(TestClient(main.app))
        uploads = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch.object(main, "UPLOAD_DIR", uploads))
        client = chromadb.EphemeralClient()
        stack.enter_context(patch.object(vector_store, "_client", return_value=client))
        stack.enter_context(patch.object(vector_store, "COLLECTION_NAME", uuid4().hex))
        stack.enter_context(patch.object(vector_store, "_active_store", None))
        stack.enter_context(patch.object(vector_store, "_active_name", None))
        self.embeddings = DeterministicFakeEmbedding(size=8)
        stack.enter_context(patch.object(vector_store, "get_embedding", return_value=self.embeddings))
        stack.enter_context(patch.dict(main.SESSION, {"analysis_id": None, "transcript": "", "media_path": None}))
        self.captions = stack.enter_context(patch.object(main, "get_youtube_transcript", return_value="Send the recording on Friday."))
        model = RunnableLambda(lambda prompt: "Réunion — vendredi")
        for module in ("config.translator", "config.extractor"):
            stack.enter_context(patch(f"{module}.get_llm", return_value=model))
        def model_reply(prompt):
            if "Find evidence" in prompt.messages[0].content:
                return '{"quotes":["Send the recording on Friday."]}'
            if "Check an answer" in prompt.messages[0].content:
                return '{"supported":true}'
            return '{"answer":"Friday."}'
        self.rag_model = stack.enter_context(patch("config.ragEngine.get_llm", return_value=RunnableLambda(model_reply)))
        stack.callback(vector_store.delete_vector_store)

    def analyze(self):
        return self.api.post("/process", json={"url": "https://example.org/recording"})

    def test_failed_index_replacement_preserves_active_report_and_retrieval(self):
        first = self.analyze()
        self.assertEqual(first.status_code, 200, first.text)
        params = {"analysis_id": first.json()["analysis_id"]}
        self.captions.return_value = "The next session is on Tuesday."
        with patch.object(type(self.embeddings), "embed_documents", side_effect=RuntimeError("provider offline")):
            self.assertEqual(self.analyze().status_code, 503)
        self.assertEqual(vector_store.search_vector_store("When?")[0].page_content, "Send the recording on Friday.")
        pdf = self.api.get("/download/transcript", params=params)
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.assertIn("R%C3%A9union", pdf.headers["content-disposition"])
        chat = self.api.post("/chat", params=params, json={"query": "When?"})
        self.assertEqual(chat.status_code, 200, chat.text)
        self.assertEqual(chat.json(), {
            "answer": "Friday.", "grounded": True,
            "sources": [{"passage": 1, "quote": "Send the recording on Friday.", "start": 0}],
        })

        next_report = self.analyze()
        self.assertEqual(next_report.status_code, 200, next_report.text)
        self.assertEqual(self.api.post("/reset", params=params).status_code, 409)
        self.assertEqual(self.api.get("/download/transcript", params=params).status_code, 409)
        self.assertEqual(self.api.get("/api/analysis", params=params).status_code, 409)
        self.assertEqual(vector_store.search_vector_store("When?")[0].page_content, self.captions.return_value)
        self.assertEqual(self.api.get("/download/media").status_code, 404)
        self.assertEqual(self.api.post("/clear").status_code, 200)
        self.assertEqual(self.api.get("/download/transcript").status_code, 404)

    def test_unanswerable_followup_and_invalid_citations(self):
        result = self.analyze().json()
        params = {"analysis_id": result["analysis_id"]}
        restored = self.api.get("/api/analysis", params=params)
        self.assertEqual(restored.json(), result)
        query = {"query": "What was the budget?", "previous_turn": {"question": "When?", "answer": "Friday."}}
        self.rag_model.return_value = RunnableLambda(lambda prompt: '{"quotes":[]}')
        reply = self.api.post("/api/chat", params=params, json=query)
        self.assertEqual(reply.status_code, 200)
        self.assertFalse(reply.json()["grounded"])
        self.assertEqual(reply.json()["sources"], [])

        self.rag_model.return_value = RunnableLambda(lambda prompt: '{"quotes":["The catering budget was 400 dollars."]}')
        reply = self.api.post("/api/chat", params=params, json=query)
        self.assertFalse(reply.json()["grounded"])
        self.assertEqual(reply.json()["sources"], [])

        self.rag_model.return_value = RunnableLambda(lambda prompt: '{"quotes":[999]}')
        self.assertEqual(self.api.post("/api/chat", params=params, json=query).status_code, 503)

    def test_quotes_locate_the_original_unicode_transcript(self):
        self.captions.return_value = "📽 First scene.   The archive is blue.\n" + "Another scene follows. " * 40
        result = self.analyze().json()
        from config.ragEngine import _sentences
        docs = vector_store.search_vector_store("archive", k=5)
        sources = _sentences(docs)
        self.assertGreater(len({s["passage"] for s in sources}), 1)
        self.assertIn("The archive is blue.", [s["quote"] for s in sources])
        for source in sources:
            offset, quote = source["start"], source["quote"]
            self.assertEqual(result["transcript"][offset:offset + len(quote)], quote)

    def test_selected_sentence_keeps_the_answer_in_its_context(self):
        self.captions.return_value = "The team chose a mascot. Their mascot is a purple penguin."
        report = self.analyze().json()

        def reply(prompt):
            if "Find evidence" in prompt.messages[0].content:
                return '{"quotes":["The team chose a mascot."]}'
            if "Check an answer" in prompt.messages[0].content:
                return '{"supported":true}'
            self.assertIn("Their mascot is a purple penguin.", prompt.messages[-1].content)
            return '{"answer":"A purple penguin."}'

        self.rag_model.return_value = RunnableLambda(reply)
        chat = self.api.post("/api/chat", params={"analysis_id": report["analysis_id"]}, json={"query": "Which mascot?"})
        self.assertEqual(chat.status_code, 200, chat.text)
        source = chat.json()["sources"][0]
        self.assertEqual(source["quote"], self.captions.return_value)
        self.assertEqual(source["start"], 0)

    def test_invalid_inputs_are_rejected_before_processing(self):
        self.assertEqual(self.api.post("/process", json={"url": "recording.wav"}).status_code, 422)
        self.assertEqual(self.api.post("/chat", json={"query": "  "}).status_code, 422)
        self.assertEqual(self.api.post("/upload", files={"file": ("empty.wav", b"")}).status_code, 400)
        self.assertEqual(self.api.post("/upload", files={"file": ("notes.txt", b"hello")}).status_code, 400)
        self.captions.assert_not_called()

    def test_malformed_caption_track_falls_through_to_valid_vtt(self):
        info = {"automatic_captions": {"en": [
            {"ext": "json3", "url": "broken"}, {"ext": "vtt", "url": "valid"},
        ]}}
        with (
            TemporaryDirectory() as cache,
            patch.object(audio_processor, "download_audio", cache),
            patch.object(audio_processor.yt_dlp, "YoutubeDL") as ydl,
            patch.object(audio_processor, "_download_text", side_effect=["invalid", "WEBVTT\n\nBread &amp; butter"]),
        ):
            ydl.return_value.__enter__.return_value.extract_info.return_value = info
            self.assertEqual(audio_processor.get_youtube_transcript("https://example.org/video"), "Bread & butter")


if __name__ == "__main__":
    unittest.main()

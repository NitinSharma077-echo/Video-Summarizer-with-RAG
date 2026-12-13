"""Opt-in evaluation using the installed Ollama and sentence embedding models."""
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import chromadb

from config import vector_store
from config.ragEngine import answer_with_sources


@unittest.skipUnless(os.getenv("RUN_LOCAL_RAG_EVAL") == "1", "requires local model weights and Ollama")
class LocalRagEvaluation(unittest.TestCase):
    def test_evidence_with_competing_storage_locations(self):
        transcript = (
            "Visitors collect paper passes at the front desk and use the green door to reach the gallery. "
            "The volunteer greeters will stay near the entrance. The lobby signs have moved away from the windows. "
            "The presenter uses a lapel microphone. The guest panel has two handheld microphones. "
            "The audio engineer checks the batteries and listens for echo near the back wall. "
            "The updated recording will be delivered on Friday. The backup copy will stay at the studio until delivery is confirmed. "
            "The editor will email the receipt and use the final recording for the handover. "
            "Lunch includes sandwiches, fruit and tea. The volunteers restock cups beside the gallery entrance. "
            "The kitchen team collects the trays and returns the serving equipment. "
            "The archive team has separate instructions. The archive boxes are stored in the blue cabinet. "
            "The cabinet is located beside the reference desk. The archivist signs out each box. "
            "Used folders must be returned to the same box. The closing team will take down the paper signs and return the lights to storage."
        )
        with (
            patch.dict(os.environ, {"STUDIO_LOCAL_ONLY": "1", "DISABLE_OLLAMA": "false"}),
            patch.object(vector_store, "_client", return_value=chromadb.EphemeralClient()),
            patch.object(vector_store, "COLLECTION_NAME", uuid4().hex),
            patch.object(vector_store, "_active_store", None),
            patch.object(vector_store, "_active_name", None),
            patch.object(vector_store, "_indexed_docs", []),
        ):
            rehearsal = "The rehearsal team chose a mascot for their group. Their mascot is a purple penguin. The team voted for it on Tuesday."
            vector_store.build_vector_store(rehearsal)
            try:
                mascot = answer_with_sources("Which mascot did the rehearsal team choose?")
                self.assertIn("purple penguin", mascot["answer"].lower())
                self.assertTrue(any("purple penguin" in s["quote"] for s in mascot["sources"]))
                vector_store.build_vector_store(transcript)
                previous = None
                for question, expected in (
                    ("Where are the archive boxes stored?", "blue cabinet"),
                    ("Where is that cabinet located?", "reference desk"),
                    ("How many dollars did lunch cost?", None),
                    ("Which mascot did the rehearsal team choose?", None),
                ):
                    with self.subTest(question=question):
                        reply = answer_with_sources(question, previous)
                        if expected is None:
                            self.assertFalse(reply["grounded"], reply)
                            self.assertEqual(reply["sources"], [])
                            continue
                        self.assertTrue(reply["grounded"], reply)
                        self.assertIn(expected, reply["answer"].lower())
                        self.assertTrue(any(expected in s["quote"].lower() for s in reply["sources"]), reply)
                        for source in reply["sources"]:
                            start, quote = source["start"], source["quote"]
                            self.assertEqual(transcript[start:start + len(quote)], quote)
                        previous = {"question": question, "answer": reply["answer"]}
            finally:
                vector_store.delete_vector_store()

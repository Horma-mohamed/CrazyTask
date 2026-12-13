"""Check that object lookup cannot invent targets or trust unrelated pages."""

import unittest
from unittest.mock import patch

from crazytask.agents import communicator_agent as comm


class _Extractor:
    def __init__(self, targets):
        self.targets = targets

    def extract(self, task):
        return self.targets


class _Lookup:
    def __init__(self, reference=None):
        self.calls = []
        self.reference = reference

    def lookup(self, target):
        self.calls.append(target)
        return self.reference


class CommunicatorTests(unittest.TestCase):
    def test_model_cannot_add_a_target_absent_from_the_task(self):
        response = {"message": {"content": '{"targets":[{"mention":"beacon","search_query":"beacon"}]}'}}
        with patch.object(comm, "_read_json", return_value=response):
            with self.assertRaisesRegex(ValueError, "absent from the user task"):
                comm.QwenTargetExtractor().extract("Fly in a circle and land.")

    def test_no_target_skips_online_lookup(self):
        lookup = _Lookup()
        result = comm.CommunicatorAgent(_Extractor(()), lookup).prepare("Fly in a circle and land.")
        self.assertEqual(lookup.calls, [])
        self.assertEqual(result.references, ())
        self.assertIn("Fly in a circle and land.", result.augmented_prompt)

    def test_unrelated_search_hit_is_rejected(self):
        target = comm.VisualTarget("red toolbox", "toolbox")
        search = {"pages": [{"title": "Wrestling event"}, {"title": "Toolbox"}]}
        unrelated = {"description": "Sports show", "extract": "A wrestling event."}
        relevant = {"description": "Container for tools", "extract": "A toolbox stores tools."}
        with patch.object(comm, "_read_json", side_effect=[search, unrelated, relevant]):
            result = comm.WikipediaReferenceLookup().lookup(target)
        self.assertEqual(result.title, "Toolbox")
        self.assertEqual(result.target, "red toolbox")

    def test_reference_is_labeled_and_original_task_is_preserved(self):
        target = comm.VisualTarget("red toolbox", "toolbox")
        reference = comm.ObjectReference("red toolbox", "Toolbox", "Container for tools",
                                         "A toolbox holds tools.", "https://en.wikipedia.org/wiki/Toolbox")
        original = "Find the red toolbox and hover beside it."
        result = comm.CommunicatorAgent(_Extractor((target,)), _Lookup(reference)).prepare(original)
        self.assertEqual(result.original_task, original)
        self.assertIn(original, result.augmented_prompt)
        self.assertIn("not camera observations", result.augmented_prompt)
        self.assertIn(reference.url, result.augmented_prompt)


if __name__ == "__main__":
    unittest.main()

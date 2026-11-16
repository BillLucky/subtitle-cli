import json
import unittest

from subtitle_cli.core import SubtitleError
from subtitle_cli.studio_handoff import (
    append_revision,
    compare_revision,
    normalize_project,
)

EDITOR = {"author": "林编辑", "role": "editor", "status": "review"}
REVIEWER = {"author": "Sam", "role": "reviewer", "status": "approved"}


def _project() -> dict:
    return {
        "id": "batch-1",
        "title": "Studio handoff",
        "cues": [
            {"start": 100, "end": 2200, "en": "One. Two.", "zh": "一。二。"},
            {"start": 2500, "end": 4000, "en": "Three.", "zh": "三。"},
        ],
        "glossary": [{"lang": "en", "find": "Three", "use": "Number three"}],
        "reviewed": [1, 0, 0],
        "comments": [
            {
                "id": "comment-1",
                "author": "Sam",
                "role": "reviewer",
                "start": 100,
                "end": 2200,
                "text": "Please listen to the pause after the first sentence.",
                "resolved": True,
            }
        ],
        "profile": {
            "name": "Client A",
            "columns": {"en": 42, "zh": 36},
            "reading_speed": {"en": 20, "zh": 18},
            "min_duration": 750,
            "max_duration": 6000,
            "min_gap": 40,
        },
    }


class HandoffTests(unittest.TestCase):
    def test_round_trip_keeps_approved_revision_and_omits_local_fields(self):
        source = _project()
        source["media"] = "/Users/editor/clip.mov"
        source["mediaName"] = "Private.mov"
        source["cues"][0]["path"] = "/Users/editor/clip.srt"
        version = append_revision(append_revision(source, EDITOR), REVIEWER)
        portable = json.dumps(version, ensure_ascii=False)
        restored = normalize_project(json.loads(portable), require_format=True)
        self.assertEqual(restored, version)
        self.assertEqual(restored["status"], "approved")
        self.assertEqual(restored["reviewed"], [0, 1])
        self.assertEqual(restored["comments"], source["comments"])
        self.assertEqual(restored["profile"], source["profile"])
        self.assertNotIn("/Users/editor", portable)
        self.assertNotIn("Private.mov", portable)

    def test_edit_invalidates_approval_without_mutating_the_saved_snapshot(self):
        version = append_revision(append_revision(_project(), EDITOR), REVIEWER)
        approved = version["revisions"][-1]
        version["cues"][0]["en"] = "A change."
        restored = normalize_project(version)
        self.assertEqual(restored["status"], "draft")
        self.assertEqual(restored["revisions"][-1], approved)
        self.assertEqual(approved["cues"][0]["en"], "One. Two.")
        comparison = compare_revision(restored, approved["id"])
        self.assertFalse(comparison["approval_current"])
        self.assertEqual(comparison["changes"][0]["after"][0]["en"], "A change.")

    def test_review_decision_requires_matching_submission_and_distinct_reviewer(self):
        source = _project()
        with self.assertRaisesRegex(SubtitleError, "Submit this version"):
            append_revision(source, REVIEWER)
        submitted = append_revision(source, EDITOR)
        with self.assertRaisesRegex(SubtitleError, "reviewer name different"):
            append_revision(submitted, {**REVIEWER, "author": EDITOR["author"]})
        submitted["glossary"][0]["use"] = "The third"
        with self.assertRaisesRegex(SubtitleError, "Submit this version"):
            append_revision(submitted, REVIEWER)

    def test_open_comments_prevent_approval_and_can_be_resolved(self):
        source = _project()
        source["comments"][0]["resolved"] = False
        submitted = append_revision(source, EDITOR)
        with self.assertRaisesRegex(SubtitleError, "Resolve all open comments"):
            append_revision(submitted, REVIEWER)
        submitted["comments"][0]["resolved"] = True
        approved = append_revision(submitted, REVIEWER)
        self.assertEqual(approved["status"], "approved")
        approved["comments"][0]["resolved"] = False
        self.assertEqual(normalize_project(approved)["status"], "draft")

    def test_split_is_compared_as_one_replacement_hunk(self):
        version = append_revision(_project(), EDITOR)
        baseline = version["revisions"][0]
        version["cues"][0:1] = [
            {"start": 100, "end": 1100, "en": "One.", "zh": "一。"},
            {"start": 1100, "end": 2200, "en": "Two.", "zh": "二。"},
        ]
        result = compare_revision(version, baseline["id"])
        self.assertEqual(
            (result["change_count"], result["changed_before"], result["changed_after"]),
            (1, 1, 2),
        )
        change = result["changes"][0]
        self.assertEqual((change["before_start"], change["after_start"]), (0, 0))
        self.assertEqual(change["before"], baseline["cues"][:1])
        self.assertEqual(change["after"], version["cues"][:2])

    def test_import_rejects_tampered_history_and_unsupported_version(self):
        version = append_revision(_project(), EDITOR)
        with self.assertRaisesRegex(SubtitleError, "Unsupported"):
            normalize_project({**version, "version": 2}, require_format=True)
        version["revisions"][0]["cues"][0]["zh"] = "被改过。"
        with self.assertRaisesRegex(SubtitleError, "fingerprint"):
            normalize_project(version, require_format=True)

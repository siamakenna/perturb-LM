"""Only synthetic descriptions and the digest field of a synthetic pilot summary."""

import csv
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import review
import rx_common

HEADER = "id gene alias protein clean hits proxy_review elig manual_review source url".split()


def case(accession, clean, eligible="True"):
    return [
        accession,
        "GENE_" + accession,
        "alias",
        "protein",
        clean,
        "hit",
        "proxy",
        eligible,
        "pending",
        "test source",
        "https://example.invalid/" + accession,
    ]


def table(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


class TestReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.umask, os.umask(0o077))
        self.root = Path(tmp.name)
        self.language = self.root / "language"
        self.language.mkdir()
        self.out = self.root / "review"
        self.queue = self.language / "audit_queue.tsv"
        self.rows = [
            case("A1", 'Synthetic "quoted" description'),
            case("B2", "Ineligible", "False"),
            case("C3", "Another synthetic description"),
        ]
        self.stage(self.rows)

    def stage(self, rows, header=HEADER):
        with self.queue.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t")
            writer.writerow(header)
            writer.writerows(rows)
        digest = hashlib.sha256(self.queue.read_bytes()).hexdigest()
        (self.language / "summary.json").write_text(
            json.dumps({"files": {"audit_queue.tsv": digest}}), encoding="utf-8"
        )

    def test_private_projection_and_stable_ids(self):
        self.assertEqual(review.generate(self.language, self.out), 2)
        blind = table(self.out / "review_blinded.tsv")
        key = table(self.out / "review_key_private.tsv")
        self.assertEqual(
            list(blind[0]),
            (
                "review_id cleaned_description alias_check proxy_check family_check "
                "source_context_check decision rationale reviewer reviewed_utc"
            ).split(),
        )
        self.assertEqual(list(key[0]), "review_id gene accession source url".split())
        expected = {
            hashlib.sha256(("private-pilot-review-v1|" + row[0]).encode()).hexdigest()[:16]: row
            for row in (self.rows[0], self.rows[2])
        }
        for rows in (blind, key):
            self.assertEqual([row["review_id"] for row in rows], sorted(expected))
        for first, second in zip(blind, key, strict=True):
            original = expected[first["review_id"]]
            self.assertEqual(first["cleaned_description"], original[4])
            self.assertTrue(all(v == "" for v in list(first.values())[2:]))
            self.assertEqual(list(second.values())[1:], [original[i] for i in (1, 0, 9, 10)])
        self.stage(reversed(self.rows))
        again = self.root / "again"
        review.generate(self.language, again)
        for path in self.out.iterdir():
            self.assertEqual(path.read_bytes(), (again / path.name).read_bytes())
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o077, 0)

    def test_changed_bytes_are_rejected_before_output(self):
        self.queue.write_bytes(self.queue.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            review.generate(self.language, self.out)
        self.assertFalse(self.out.exists())

    def test_malformed_or_ambiguous_queue(self):
        for rows in (
            [],
            [case("A1", "Blank flag", "")],
            [case("A1", "Hidden", "False")],
            [case("A1", "")],
            [case("", "Description")],
            [self.rows[0]] * 2,
            [self.rows[0][:-1]],
            [self.rows[0] + ["unknown"]],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.stage(rows)
                review.generate(self.language, self.out)
        self.stage(self.rows, HEADER + ["unexpected"])
        with self.assertRaisesRegex(ValueError, "header"):
            review.generate(self.language, self.out)
        self.assertFalse(self.out.exists())

    def test_refuses_prior_decisions(self):
        self.rows[0][8] = "reviewed"
        self.stage(self.rows)
        with self.assertRaisesRegex(ValueError, "unreviewed"):
            review.generate(self.language, self.out)
        self.assertFalse(self.out.exists())

    def test_protected_paths_and_no_overwrite(self):
        with patch.object(rx_common, "CHECKOUT", self.root.resolve()):
            with self.assertRaisesRegex(ValueError, "checkout"):
                review.generate(self.language, self.out)
        with self.assertRaisesRegex(ValueError, "separate"):
            review.generate(self.language, self.language / "nested")
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            review.generate(self.language, self.out)
        self.assertEqual(list(self.out.iterdir()), [])


if __name__ == "__main__":
    unittest.main()

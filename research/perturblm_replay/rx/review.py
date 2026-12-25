"""Build two private review tables from the pilot queue without reading scores."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

from perturb_lm.engineering.replay_paths import private_path
from rx_common import prepare_output, require

QUEUE = "audit_queue.tsv"
HEADER = "id gene alias protein clean hits proxy_review elig manual_review source url".split()
CHECKS = (
    "alias_check",
    "proxy_check",
    "family_check",
    "source_context_check",
    "decision",
    "rationale",
    "reviewer",
    "reviewed_utc",
)


def read_queue(language: Path) -> dict[str, dict[str, str]]:
    queue = language / QUEUE
    summary = language / "summary.json"
    for path in (queue, summary):
        require(path.is_file() and not path.is_symlink(), f"Expected local file {path.name}")
    expected = json.loads(summary.read_bytes())["files"][QUEUE]
    raw = queue.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected, "Audit queue digest mismatch")

    reader = csv.DictReader(
        io.StringIO(raw.decode("utf-8"), newline=""), delimiter="\t", strict=True
    )
    require(reader.fieldnames == HEADER, "Unexpected pilot queue header")
    cases = {}
    for row in reader:
        require(None not in row and None not in row.values(), "Malformed queue row")
        require(row["elig"] in ("True", "False"), "Invalid pilot eligibility flag")
        if row["elig"] == "False":
            continue
        require(row["manual_review"] == "pending", "Expected an unreviewed pilot queue")
        required = ("id", "clean", "gene", "source", "url")
        require(all(row[k].strip() for k in required), "Incomplete review case")
        token = ("private-pilot-review-v1|" + row["id"]).encode("utf-8")
        review_id = hashlib.sha256(token).hexdigest()[:16]
        require(review_id not in cases, "Duplicate accession or review ID collision")
        cases[review_id] = row
    require(cases, "No eligible pilot descriptions")
    return cases


def generate(language: Path, out: Path) -> int:
    cases = read_queue(language)
    require(not out.is_symlink(), "Output must be a new directory")
    dest = prepare_output(out, language)
    with (
        (dest / "review_blinded.tsv").open("x", encoding="utf-8", newline="") as first,
        (dest / "review_key_private.tsv").open("x", encoding="utf-8", newline="") as second,
    ):
        blind = csv.writer(first, delimiter="\t", lineterminator="\n")
        key = csv.writer(second, delimiter="\t", lineterminator="\n")
        blind.writerow(("review_id", "cleaned_description", *CHECKS))
        key.writerow(("review_id", "gene", "accession", "source", "url"))
        for rid in sorted(cases):
            row = cases[rid]
            blind.writerow((rid, row["clean"], *([""] * len(CHECKS))))
            key.writerow((rid, row["gene"], row["id"], row["source"], row["url"]))
    return len(cases)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        local_language = private_path(args.language)
        local_out = private_path(args.out)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    try:
        count = generate(local_language, local_out)
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as exc:
        parser.error(
            f"Cannot prepare review tables ({type(exc).__name__}). Check inputs and output."
        )
    print(f"Prepared {count} private review cases. All reviewer fields are blank.")


if __name__ == "__main__":
    main()

# Private description review

Run this step on the same device as the [description pilot](README.md). It requires only Python 3.12, the source tree on `PYTHONPATH` as in the [replay setup](../README.md) and a completed local pilot. Set `R` to `research/perturblm_replay` and `PRIVATE` to the private run directory outside the checkout.

```bash
python -B "$R/rx/test_review.py"
python -B "$R/rx/review.py" --language "$PRIVATE/language" --out "$PRIVATE/review"
```

Choose a fresh output directory. The generator checks the SHA-256 of `audit_queue.tsv` against its entry in `summary.json`. It takes every description marked eligible by the pilot, including cases that might never receive a retrieval score. It uses no score tables, coverage filters or fold assignments. A digest confirms agreement with the supplied summary. Keep that summary from a trusted run.

## Two passes

1. Open **review_blinded.tsv** as plain text with tab-separated fields. Keep the second file closed. Review the cleaned description for residual aliases, identifying clues and family-specific wording. Record the first-pass observations in `alias_check`, `proxy_check` and `family_check`. Preserve this assessment before opening the key.
2. Use **review_key_private.tsv** to look up the source by `review_id`. Check the accession, gene and source context against the frozen annotation snapshot. Record the source check, decision under the study protocol, rationale, reviewer and UTC date or timestamp. Leave unresolved cases explicit. A current source page may differ from the frozen release.

The generator leaves all assessment fields blank. It neither adjudicates cases nor changes the pilot. Each ID uses the first 16 hexadecimal digits of SHA-256 over the UTF-8 string `private-pilot-review-v1|` followed by the accession. This preserves the historical IDs. The new worksheet omits prior automated flags. IDs are pseudonyms and descriptions may identify a subject.

Keep both files, review notes and all working copies private on the executing device. Exclude them from Git and transfer packages. Regenerate the blank forms locally on any other authorized device.

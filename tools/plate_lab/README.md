# Synthetic ranking lab

Use Python 3.12. Run the following from the repository root in a fresh virtual environment. The builder creates a new plate-pages directory under its working directory and refuses to overwrite it.

```bash
python -m pip install -r tools/plate_lab/requirements.txt
python -m unittest discover -s tools/plate_lab
preview=$(mktemp -d)
script="$PWD/tools/plate_lab/lab.py"
(cd "$preview" && python "$script" --build)
python tools/plate_lab/lab.py --serve
```

Open http://127.0.0.1:8765/#lab to recompute on each change. The server binds to loopback only and accepts a fixed set of synthetic configurations. Stop it with Ctrl+C. The generated index.html is self-contained. GitHub Pages serves the precomputed version. To test it after installing the web dependencies, run the following from the repo root.

```bash
node apps/web/scripts/check-pages.mjs "$preview/plate-pages/index.html"
```

Each setting combines one of 12 query wells, four exclusion masks, three shared coordinate effects and three mappings. Seed 261225 fixes all generated inputs. The query itself is always excluded. NumPy and scikit-learn receive identical features. Ridge uses 48 independent simulated training pairs with no intercept. Ranking uses cosine similarity over individual candidate wells, stable ordering for ties and score-threshold AP. The lab checks score gaps, full ranking and defined AP before returning results. The JSON download records the settings, library versions, query vector and both scores per candidate. Candidate indices are zero-based, in plate order, with 12 wells per plate in row-major order.

Try the default query with strong position effect and ridge alpha 100, then change the coordinate exclusion. Select A-plate well C2 to see undefined AP. The synthetic labels, six features and well-level scoring make this a software demonstration. It provides no evidence about the historical treatment-level benchmark.

# plots/

Figure catalog. Each numbered subfolder holds one kind of figure (PNG + SVG). See
`docs/VISUALIZATION_GUIDE.md` for what each answers and how to read it.

Generated images are not committed (repository policy: generated files stay out of
git; `*.png` is already ignored). Regenerate the synthetic examples with:

    python scripts/run_demo_pipeline.py --plots-dir plots

Real-data figures are written to `<run>/plots/` by every matrix run and embedded in
`<run>/validation_report.html`.

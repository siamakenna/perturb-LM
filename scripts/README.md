# Command guide

[Project overview](../README.md) · [Research workflows](../research/README.md) · [Local verification](../docs/KNOWN_GOOD_LOCAL_RUN.md)

Run commands from the checkout root. Use the project environment for ordinary development and the [pinned replay environment](../research/perturblm_replay/README.md) for research. Keep each run in a fresh output directory.

| Task | Entry point | Scope |
| --- | --- | --- |
| Exercise the core package | [Phase 1 smoke](run_phase1_smoke.py) | Synthetic data |
| Check profile loading and diagnostics | [Phase 2 smoke](run_phase2_jump_smoke.py) | Synthetic JUMP profiles |
| Check projection and alignment | [Phase 3B](run_phase3b_projection_smoke.py) · [Phase 3C](run_phase3c_alignment_smoke.py) | Synthetic features and queries |
| Inspect public reporting | [Copy consistency](check_public_copy_consistency.py) · [Comparator figure](render_strict_comparison.py) | Existing public aggregates |
| Review acquisition and support | [Layout audit](audit_phase5_2_layouts.py) · [Guide audit](audit_phase5_guide_support.py) · [Query audit](audit_phase5_queries.py) | Protocol-specific inputs |
| Review the historical comparison | [Phase 3C alignment](run_phase3c_alignment.py) · [Comparator tools](comparator_tools.py) | See the [comparator guide](../docs/PHASE4_COMPARATOR_TOOLS.md) |

## Synthetic checks

```bash
python scripts/run_phase1_smoke.py --out outputs/phase1
python scripts/run_phase2_jump_smoke.py --out outputs/phase2
python scripts/run_phase3b_projection_smoke.py --out outputs/phase3b --seed 0
python scripts/run_phase3c_alignment_smoke.py --out outputs/phase3c --seed 0
python scripts/check_public_copy_consistency.py
```

The four smoke workflows check execution contracts. Their metrics cannot support scientific conclusions. Use the [continuous integration configuration](../.github/workflows/ci.yml) for optional dependency groups and the complete automated test sequence.

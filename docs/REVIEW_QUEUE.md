# Review queue

Snapshot after [#113](https://github.com/siamakenna/perturb-LM/pull/113) at ad7927b. Check the [open issues](https://github.com/siamakenna/perturb-LM/issues) and [pull requests](https://github.com/siamakenna/perturb-LM/pulls) before acting. Keep the historical benchmark unchanged.

## Publication and review

| Issues | Next evidence or decision |
| --- | --- |
| [#52](https://github.com/siamakenna/perturb-LM/issues/52) and [#30](https://github.com/siamakenna/perturb-LM/issues/30) | Resolve the gene-aware text contract. Review identifier sentinels, spatial exclusions, treatment and control coverage, and the independent-acquisition criterion. Report unsupported queries explicitly. |
| [#28](https://github.com/siamakenna/perturb-LM/issues/28) and [#29](https://github.com/siamakenna/perturb-LM/issues/29) | Reconcile original run receipts with the [historical table](benchmark/README.md). A published aggregate alone cannot validate the embedding order or per-query scores. Avoid duplicate reruns when receipts suffice. |
| [#26](https://github.com/siamakenna/perturb-LM/issues/26) | Validate a clean checkout and an installed wheel. Compare numerical output with original tolerances and document differences. |
| [#31](https://github.com/siamakenna/perturb-LM/issues/31) and [#32](https://github.com/siamakenna/perturb-LM/issues/32) | Authors confirm venue, overlap disclosure, ownership and licensing. Keep approval distinct from test results. |
| [#33](https://github.com/siamakenna/perturb-LM/issues/33) | Verify the deployed revision and routes separately on Pages and Vercel. The static site and the Next.js application have separate builds. |
| [#55](https://github.com/siamakenna/perturb-LM/issues/55) | Scope image QC separately. Establish provenance and matching support before introducing additional representations. |

## Pull requests

| Group | Review action |
| --- | --- |
| [#109](https://github.com/siamakenna/perturb-LM/pull/109) | Review the 567-file proposal in smaller functional groups. Compare the runner, eligibility masks, tie handling, controls and tests against current main. Preserve contributor credit. Do not import generated artifacts. |
| [#67](https://github.com/siamakenna/perturb-LM/pull/67) | Compare the proposed command-file handling with the current package workflow. Reproduce the failure before resolving conflicts. |
| [#35](https://github.com/siamakenna/perturb-LM/pull/35) and [#46](https://github.com/siamakenna/perturb-LM/pull/46) | Likely superseded. Check lockfile coverage before closure. Current direct ranges start at PostCSS 8.5.32 and Vitest 4.1.12, above the proposed versions. |
| [#20](https://github.com/siamakenna/perturb-LM/pull/20), [#21](https://github.com/siamakenna/perturb-LM/pull/21), [#22](https://github.com/siamakenna/perturb-LM/pull/22) | Refresh separately on the current lockfile. Test responsive classes, DOM interactions and Node compatibility. |
| [#13](https://github.com/siamakenna/perturb-LM/pull/13), [#14](https://github.com/siamakenna/perturb-LM/pull/14), [#36](https://github.com/siamakenna/perturb-LM/pull/36) | Check action runtime support, install caching and workflow permissions on fresh heads. |
| [#17](https://github.com/siamakenna/perturb-LM/pull/17) | Test the major Transformers change in isolation. Verify tokenizer and pooling behavior against pinned fixtures before changing requirements. |

## Website checks

The [Pages source](../site/) uses synthetic treatment letters. The [Next.js app](../apps/web/) uses a separate synthetic ranking. Neither reads research outputs. Run the following from the checkout root with the project's Node and pnpm versions. Use an installed Chromium via CHROMIUM_PATH or install the Playwright Chromium browser.

```bash
cd apps/web
pnpm install --frozen-lockfile
pnpm run lint
pnpm run typecheck
pnpm test
pnpm run build
node scripts/check-pages.mjs
```

Review the static index under the repository path and verify the nested 404 link. Check the four Next.js routes and valid, empty and overlength mock search requests. An approved merge touching site files triggers the existing Pages deployment workflow. Verify its result before reporting deployment.

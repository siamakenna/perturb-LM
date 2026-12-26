import Link from "next/link";
import {
  ArrowRight,
  CheckCircle2,
  FlaskConical,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import { RankExplorer } from "@/components/rank-explorer";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";

const pipeline = [
  [
    "Biological language query",
    "Researcher describes a phenotype or mechanism.",
  ],
  [
    "Frozen text representation",
    "Encode the permitted text with a fixed language model.",
  ],
  ["Lightweight alignment", "Fit the projection on the training split only."],
  [
    "Morphology-profile retrieval",
    "Profile-space ranking before any image-level claim.",
  ],
  [
    "Perturbation-level evaluation",
    "Metrics aggregate at the perturbation level.",
  ],
];

export default function HomePage() {
  return (
    <main id="main">
      <section className="relative overflow-hidden">
        <div
          className="micro-dot-field absolute inset-x-0 top-0 h-96 opacity-60"
          aria-hidden="true"
        />
        <div className="relative mx-auto grid max-w-7xl gap-12 px-4 py-20 sm:px-6 lg:grid-cols-[1.05fr_0.95fr] lg:px-8 lg:py-28">
          <div>
            <div className="mb-6 flex flex-wrap gap-2">
              {[
                "Controlled benchmark",
                "CPJUMP1 profiles",
                "Synthetic explorer",
              ].map((label) => (
                <Badge key={label}>{label}</Badge>
              ))}
            </div>
            <h1 className="max-w-4xl text-5xl font-semibold leading-tight tracking-normal text-ink sm:text-6xl">
              Find similar microscopy images{" "}
              <em className="font-display text-teal">from pixels alone.</em>
            </h1>
            <p className="mt-6 max-w-2xl text-lg leading-8 text-ink/70">
              Try the image search prototype without treatment labels. Explore
              language retrieval separately with the Cell Painting benchmark.
            </p>
            <a
              className="mr-5 mt-5 inline-block font-semibold text-teal underline underline-offset-4"
              href="https://siamakenna.github.io/perturb-LM/pilot.html"
            >
              Try image search ↗
            </a>
            <a
              className="mt-5 inline-block font-semibold text-teal underline underline-offset-4"
              href="https://siamakenna.github.io/perturb-LM/#lab"
            >
              Compare NumPy and scikit-learn ↗
            </a>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link
                href="/demo"
                className="inline-flex h-12 items-center gap-2 rounded-md bg-ink px-5 text-sm font-semibold text-white shadow-soft transition hover:bg-slate-800"
              >
                Try the illustrative demo <ArrowRight className="h-4 w-4" />
              </Link>
              <Link
                href="/dashboard"
                className="inline-flex h-12 items-center rounded-md border border-ink/15 bg-white/70 px-5 text-sm font-semibold text-ink transition hover:bg-white"
              >
                Historical dashboard
              </Link>
            </div>
          </div>
          <RankExplorer />
        </div>
      </section>

      <section
        id="why-leakage"
        className="mx-auto max-w-7xl px-4 py-16 sm:px-6 lg:px-8"
      >
        <div className="grid gap-8 lg:grid-cols-[0.8fr_1.2fr]">
          <div>
            <h2 className="text-3xl font-semibold text-ink">
              Why leakage matters
            </h2>
            <p className="mt-4 text-ink/70">
              Treatment names, target sequences, plates, wells, and replicates
              can make retrieval look stronger than it is. Perturb-LM treats
              those shortcuts as measurable failure modes.
            </p>
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            <Card>
              <TriangleAlert className="h-6 w-6 text-violet" />
              <h3 className="mt-4 text-xl font-semibold">Naive evaluation</h3>
              <p className="mt-2 text-sm leading-6 text-ink/65">
                Can reward exact treatment identifiers, target sequences,
                replicate structure, and acquisition artifacts.
              </p>
            </Card>
            <Card>
              <ShieldCheck className="h-6 w-6 text-teal" />
              <h3 className="mt-4 text-xl font-semibold">
                Leakage-aware evaluation
              </h3>
              <p className="mt-2 text-sm leading-6 text-ink/65">
                Removes identifiers, reports evaluable queries, and tests
                held-out and plate/well-aware conditions.
              </p>
            </Card>
          </div>
        </div>
      </section>

      <section id="benchmark" className="bg-white/45 py-16">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <h2 className="text-3xl font-semibold text-ink">
            How the system works
          </h2>
          <div className="mt-8 grid gap-4 lg:grid-cols-5">
            {pipeline.map(([title, copy], index) => (
              <Card key={title} className="shadow-none">
                <div className="grid h-9 w-9 place-items-center rounded-md bg-teal/10 text-sm font-bold text-teal">
                  {index + 1}
                </div>
                <h3 className="mt-4 font-semibold text-ink">{title}</h3>
                <p className="mt-2 text-sm leading-6 text-ink/65">{copy}</p>
              </Card>
            ))}
          </div>
        </div>
      </section>

      <section className="mx-auto grid max-w-7xl gap-6 px-4 py-16 sm:px-6 lg:grid-cols-3 lg:px-8">
        {[
          [
            "Benchmark",
            "Compare the frozen methods and their evaluation population.",
            "docs/benchmark/README.md",
          ],
          [
            "CPU replay",
            "Start with checks that require no research data.",
            "research/perturblm_replay/README.md",
          ],
          [
            "Publication audit",
            "Review the limits on claims and replication.",
            "docs/benchmark/publication-audit.md",
          ],
        ].map(([title, copy, path]) => (
          <Card key={path}>
            <CheckCircle2 className="h-6 w-6 text-teal" />
            <h3 className="mt-4 text-xl font-semibold">
              <a
                className="underline underline-offset-4"
                href={
                  "https://github.com/siamakenna/perturb-LM/blob/main/" + path
                }
              >
                {title} ↗
              </a>
            </h3>
            <p className="mt-2 text-sm leading-6 text-ink/80">{copy}</p>
          </Card>
        ))}
      </section>

      <footer className="border-t border-ink/10 px-4 py-10 sm:px-6 lg:px-8">
        <div className="mx-auto flex max-w-7xl flex-col gap-4 text-sm text-ink/60 md:flex-row md:items-center md:justify-between">
          <div className="flex items-center gap-2">
            <FlaskConical className="h-4 w-4" />
            <span>Synthetic research interface.</span>
          </div>
          <div className="flex flex-wrap gap-4">
            <Link href="/dashboard" className="hover:text-ink">
              Dashboard
            </Link>
            <Link href="/methods" className="hover:text-ink">
              Methods
            </Link>
            <Link href="/demo" className="hover:text-ink">
              Prototype
            </Link>
            <Link
              href="https://github.com/siamakenna/perturb-LM"
              className="hover:text-ink"
            >
              Repository
            </Link>
          </div>
        </div>
      </footer>
    </main>
  );
}

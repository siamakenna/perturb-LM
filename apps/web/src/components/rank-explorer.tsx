"use client";

import { useState } from "react";

// A synthetic positive label, with two potential shortcuts and two unrelated candidates.
const candidates = [
  { label: "A", plate: "I", well: "D2", score: 95 },
  { label: "B", plate: "II", well: "B2", score: 86 },
  { label: "A", plate: "II", well: "A1", score: 72 },
  { label: "C", plate: "III", well: "C3", score: 51 },
];

export function RankExplorer() {
  const [plate, setPlate] = useState(true);
  const [well, setWell] = useState(true);
  const gallery = candidates.filter(
    (row) => !(plate && row.plate === "I") && !(well && row.well === "A1"),
  );
  const rank = gallery.findIndex((row) => row.label === "A") + 1;
  return (
    <section
      aria-labelledby="rank-heading"
      className="rounded-2xl bg-ink p-6 text-white sm:p-9"
    >
      <p className="text-xs font-semibold uppercase tracking-widest text-[#b6abff]">
        Synthetic ranking
      </p>
      <h2 id="rank-heading" className="mt-3 text-2xl font-semibold">
        Which match counts?
      </h2>
      <p className="mt-2 text-sm text-white/80">
        Query A · Plate I · Well A1. The query itself is absent.
      </p>
      <fieldset className="my-5 flex flex-wrap gap-4 text-sm">
        <legend className="mb-2">Exclude candidates sharing the same</legend>
        <label>
          <input
            type="checkbox"
            checked={plate}
            onChange={(e) => setPlate(e.target.checked)}
          />{" "}
          Plate
        </label>
        <label>
          <input
            type="checkbox"
            checked={well}
            onChange={(e) => setWell(e.target.checked)}
          />{" "}
          Well coordinate
        </label>
      </fieldset>
      <ol className="space-y-3">
        {candidates.map((row) => {
          const active = gallery.includes(row);
          return (
            <li key={row.score} className="text-sm">
              <div className="flex justify-between gap-2">
                <span>
                  {row.label} · Plate {row.plate} · {row.well}
                </span>
                <span>
                  {active
                    ? row.label === "A"
                      ? "Match"
                      : "Other"
                    : "Excluded"}
                </span>
              </div>
              <div className="mt-1 h-2 rounded bg-white/10">
                <div
                  className={`h-full rounded ${!active ? "bg-white/20" : row.label === "A" ? "bg-[#62c7bd]" : "bg-[#b6abff]"}`}
                  style={{ width: row.score + "%" }}
                />
              </div>
            </li>
          );
        })}
      </ol>
      <p
        role="status"
        className="mt-6 border-t border-white/30 pt-4 font-semibold"
      >
        {rank
          ? "First match at rank " + rank
          : "No match remains. Average precision is undefined."}
      </p>
      <p className="mt-2 text-sm text-white/75">
        Bar lengths show invented similarities. No research records are used.
      </p>
    </section>
  );
}

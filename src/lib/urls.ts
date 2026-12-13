/**
 * Page addresses. The newest round lives at /results and the newest
 * season at /standings; every other one has a year (and round) in its path.
 */
import { loadResults } from "./players";

const results = loadResults();

const seasons = Object.keys(results).sort();
const newestSeason = seasons[seasons.length - 1];
const newestRound = String(
  Math.max(...Object.keys(results[newestSeason]).map(Number))
);

export const roundUrl = (season: string | number, round: string | number) =>
  String(season) === newestSeason && String(round) === newestRound
    ? "/results"
    : `/results/${season}/${round}`;

export const seasonUrl = (season: string | number) =>
  String(season) === newestSeason ? "/standings" : `/standings/${season}`;

export const pairUrl = (a: string, b: string) => `/head-to-head/${a}/${b}`;

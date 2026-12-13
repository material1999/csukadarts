/**
 * Head to head helpers: look at a pair from the point of view of one
 * of the two players (the data stores each pair once, alphabetically).
 */
import { loadHeadToHead } from "./players";

export interface Side {
  id: string;
  wins: number;
  legs: number;
}

/** Pair key as stored in the data: "a__b", ids in alphabetical order. */
export const pairKey = (x: string, y: string) =>
  [x, y].sort().join("__");

/** Every ordered pair that has met (both x/y and y/x). */
export function allOrderedPairs(): { a: string; b: string }[] {
  const { pairs } = loadHeadToHead();

  return Object.values<any>(pairs).flatMap((pair) => [
    { a: pair.a, b: pair.b },
    { a: pair.b, b: pair.a },
  ]);
}

/** The pair of x and y, seen from x. */
export function perspective(x: string, y: string) {
  const pair = loadHeadToHead().pairs[pairKey(x, y)];
  const mine = x === pair.a;

  const pick = (record: any) => ({
    matches: record.matches,
    wins: mine ? record.a_wins : record.b_wins,
    losses: mine ? record.b_wins : record.a_wins,
    legsWon: mine ? record.a_legs : record.b_legs,
    legsLost: mine ? record.b_legs : record.a_legs,
  });

  return {
    me: x,
    opponent: y,
    ...pick(pair),
    seasons: pair.seasons.map((season: any) => ({
      season: season.season,
      ...pick(season),
    })),
    group: pick(pair.group),
    knockout: pick(pair.knockout),
    semi: pick(pair.semi),
    bronze: pick(pair.bronze),
    final: pick(pair.final),
    currentStreak: pair.current_streak,
    longestStreak: {
      me: pair.longest_streak[x],
      opponent: pair.longest_streak[y],
    },
    // newest last, scores from x's point of view
    meetings: pair.meetings.map((m: any) => ({
      date: m.date,
      season: m.season,
      round: m.round,
      phase: m.phase,
      score: mine ? m.a_score : m.b_score,
      opponentScore: mine ? m.b_score : m.a_score,
      winner: m.winner,
    })),
  };
}

/**
 * Shared data helpers for the pages (run at build time only).
 *
 * - player bios      src/assets/players/player_bio.csv
 * - generated data   public/results/generated/*.json  (see scripts/update_data.py)
 * - avatars          src/assets/players/avatar/<player_id>.jpg
 */
import fs from "node:fs";
import path from "node:path";
import { getImage } from "astro:assets";

// ============================================================
// Types
// ============================================================

export interface PlayerBio {
  player_id: string;
  player: string;
  nickname: string;
  walk_on_music: string;
  date_of_birth: string;
  nationality: string;
  hometown: string;
  darts_used: string;
  career_180s: string;
}

// ============================================================
// Files
// ============================================================

const BIO_FILE = path.join(
  process.cwd(),
  "src",
  "assets",
  "players",
  "player_bio.csv"
);

const GENERATED_DIR = path.join(
  process.cwd(),
  "public",
  "results",
  "generated"
);

const readGenerated = (file: string) =>
  JSON.parse(fs.readFileSync(path.join(GENERATED_DIR, file), "utf-8"));

// ============================================================
// Generated JSON (created by scripts/update_data.py)
// ============================================================

/** Home page data: season, last round, top standings. */
export const loadHome = () => readGenerated("home.json");

/** Standings, round list and highlights of every season, keyed by year. */
export const loadStandings = (): Record<string, any> =>
  readGenerated("standings.json");

/** Every pair of players that has met: matrix, details, meetings. */
export const loadHeadToHead = () => readGenerated("head_to_head.json");
export const loadRecords = () => readGenerated("records.json");

/** Every round of every season: matches, tables, podium, season table. */
export const loadResults = (): Record<string, Record<string, any>> =>
  readGenerated("results.json");

/** Every season added up: table, season champions, records. */
export const loadAllTime = () => readGenerated("all_time.json");

/** Statistics of every player, keyed by player_id. */
export const loadPlayerStats = (): Record<string, any> =>
  readGenerated("players.json");

// ============================================================
// Player bios
// ============================================================

let bios: PlayerBio[] | null = null;

/** All players in the order of player_bio.csv. */
export function loadPlayers(): PlayerBio[] {
  if (bios) {
    return bios;
  }

  const lines = fs
    .readFileSync(BIO_FILE, "utf-8")
    .split("\n")
    .filter((line) => line.trim() !== "");

  const headers = lines[0].split(";").map((h) => h.trim());

  bios = lines.slice(1).map((line) => {
    const values = line.split(";");

    return Object.fromEntries(
      headers.map((header, index) => [
        header,
        values[index]?.trim() || "",
      ])
    ) as unknown as PlayerBio;
  });

  return bios;
}

/** Players sorted by family name, then first name. */
export function loadPlayersByFamilyName(): PlayerBio[] {
  const split = (name: string) => {
    const parts = name.trim().split(/\s+/);

    return {
      first: parts[0],
      family: parts.slice(1).join(" "),
    };
  };

  return [...loadPlayers()].sort((a, b) => {
    const nameA = split(a.player);
    const nameB = split(b.player);

    return (
      nameA.family.localeCompare(nameB.family, "hu") ||
      nameA.first.localeCompare(nameB.first, "hu")
    );
  });
}

export const getPlayer = (id: string) =>
  loadPlayers().find((player) => player.player_id === id);

/** Real name, or the id if the player is unknown. */
export const getPlayerName = (id: string) =>
  getPlayer(id)?.player || id;

export const getPlayerNickname = (id: string) =>
  getPlayer(id)?.nickname || "";

// ============================================================
// Avatars
// ============================================================

const avatars = import.meta.glob("../assets/players/avatar/*.jpg", {
  eager: true,
  import: "default",
}) as Record<string, ImageMetadata>;

// imported through Vite, so the files are part of the build (a /src/ path
// only works on the dev server)
const walkOns = import.meta.glob("../assets/players/walk_on/*.mp3", {
  eager: true,
  query: "?url",
  import: "default",
}) as Record<string, string>;

/** Address of a player's walk-on music, if there is a file. */
export const getWalkOnUrl = (id: string): string | undefined =>
  walkOns[`../assets/players/walk_on/${id}.mp3`];

/** Avatar image of a player (default.jpg if there is none). */
export const getAvatar = (id: string): ImageMetadata =>
  avatars[`../assets/players/avatar/${id}.jpg`] ??
  avatars["../assets/players/avatar/default.jpg"];

/** Small optimised avatar url, e.g. for tables. */
export async function getAvatarUrl(id: string, size = 72) {
  const image = await getImage({
    src: getAvatar(id),
    width: size,
    height: size,
    format: "webp",
  });

  return image.src;
}

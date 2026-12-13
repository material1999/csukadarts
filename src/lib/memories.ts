/**
 * Photos and texts of the Memories page (run at build time only).
 *
 * Photos live in src/assets/memories/ (see the README there). They are
 * found by folder, resized with astro:assets and need no list anywhere.
 */
import { getImage } from "astro:assets";
import memories from "../assets/memories/memories.json";

export interface Photo {
  /** small version for grids */
  thumb: string;
  thumbWidth: number;
  thumbHeight: number;
  /** large version for the lightbox */
  full: string;
  alt: string;
  caption?: string;
  /** path inside the memories folder, e.g. seasons/2025/a.jpg */
  path: string;
}

const files = import.meta.glob(
  "../assets/memories/**/*.{jpg,jpeg,png,webp,JPG,JPEG,PNG,WEBP}",
  { eager: true, import: "default" }
) as Record<string, ImageMetadata>;

const PREFIX = "../assets/memories/";

const entries = Object.entries(files)
  .map(([key, image]) => ({ path: key.slice(PREFIX.length), image }))
  .sort((a, b) => a.path.localeCompare(b.path, "en", { numeric: true }));

export const content = memories;

const captions = (memories.captions ?? {}) as Record<string, string>;

async function toPhoto(path: string, image: ImageMetadata): Promise<Photo> {
  const thumb = await getImage({ src: image, width: 700, format: "webp" });
  const full = await getImage({ src: image, width: 2000, format: "webp" });
  const name = path.split("/").pop()!.replace(/\.[^.]+$/, "");

  return {
    thumb: thumb.src,
    thumbWidth: Number(thumb.attributes.width),
    thumbHeight: Number(thumb.attributes.height),
    full: full.src,
    alt: captions[path] ?? name.replace(/[-_]+/g, " "),
    caption: captions[path],
    path,
  };
}

/** All photos directly inside a folder (e.g. "seasons/2025"), by file name. */
export async function photosIn(folder: string): Promise<Photo[]> {
  return Promise.all(
    entries
      .filter((e) => e.path.startsWith(`${folder}/`) && !e.path.slice(folder.length + 1).includes("/"))
      .map((e) => toPhoto(e.path, e.image))
  );
}

/** One photo by name without extension, e.g. ("winners", "2025-round-8"). */
export async function photoNamed(folder: string, name: string): Promise<Photo | undefined> {
  const entry = entries.find(
    (e) =>
      e.path.startsWith(`${folder}/`) &&
      e.path.slice(folder.length + 1).replace(/\.[^.]+$/, "") === name
  );

  return entry ? toPhoto(entry.path, entry.image) : undefined;
}

/** The seasons that have a folder in seasons/ (plus the ones given). */
export function seasonFolders(extra: string[] = []): string[] {
  const found = new Set<string>(extra);

  for (const e of entries) {
    const match = e.path.match(/^seasons\/([^/]+)\//);
    if (match) found.add(match[1]);
  }

  return [...found].sort().reverse();
}

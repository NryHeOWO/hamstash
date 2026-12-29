export interface JumpTargetEpisodeLike {
  filename: string;
  rel_path: string;
}

export interface DetailJumpTarget {
  season?: string | null;
  filename?: string | null;
  relPath?: string | null;
}

export interface ResolvedJumpTarget {
  episodeRelPath: string | null;
  seasonName: string | null;
}

const SEASON_NUM_RE = /^season\s*(\d+)\b/i;
const MOVIE_OVA_RE = /剧场版|劇場版|movie|\bova\b/i;
const SPECIAL_RE = /specials?|others?|\bsp\b/i;

function normalizeRelPath(value: string | null | undefined): string | null {
  if (!value) return null;
  return value.replace(/\\/g, "/");
}

function seasonAscSortKey(name: string): [number, number, string] {
  const clean = name.trim();
  const cf = clean.toLowerCase();
  const match = SEASON_NUM_RE.exec(clean);
  if (match) {
    const num = parseInt(match[1], 10);
    return num >= 1 ? [0, num, cf] : [3, 0, cf];
  }
  if (SPECIAL_RE.test(clean)) return [3, 0, cf];
  if (MOVIE_OVA_RE.test(clean)) return [2, 0, cf];
  return [1, 0, cf];
}

function compareSeasonAsc(a: string, b: string): number {
  const [tierA, numA, cfA] = seasonAscSortKey(a);
  const [tierB, numB, cfB] = seasonAscSortKey(b);
  if (tierA !== tierB) return tierA - tierB;
  if (numA !== numB) return numA - numB;
  return cfA.localeCompare(cfB, undefined, { numeric: true });
}

export function resolveLibraryJumpTarget(
  seasons: Record<string, JumpTargetEpisodeLike[]>,
  target: DetailJumpTarget,
): ResolvedJumpTarget {
  const seasonEntries = Object.entries(seasons);
  const normRel = normalizeRelPath(target.relPath);

  if (normRel) {
    for (const [seasonName, episodes] of seasonEntries) {
      for (const ep of episodes) {
        if (normalizeRelPath(ep.rel_path) === normRel) {
          return { episodeRelPath: ep.rel_path, seasonName };
        }
      }
    }
  }

  const rawSeason = target.season?.trim() || null;
  const targetFilename = target.filename || null;

  if (rawSeason) {
    const seasonKeys = Object.keys(seasons);
    const rawSeasonCf = rawSeason.toLowerCase();
    const matchedSeason =
      seasonKeys.find((name) => name === rawSeason) ??
      seasonKeys.find((name) => name.trim().toLowerCase() === rawSeasonCf) ??
      null;

    if (matchedSeason) {
      if (targetFilename) {
        const ep = seasons[matchedSeason].find((item) => item.filename === targetFilename);
        if (ep) {
          return { episodeRelPath: ep.rel_path, seasonName: matchedSeason };
        }
      }
      return { episodeRelPath: null, seasonName: matchedSeason };
    }

    if (targetFilename) {
      for (const [seasonName, episodes] of seasonEntries) {
        for (const ep of episodes) {
          const epRel = normalizeRelPath(ep.rel_path);
          if (!epRel) continue;
          const parts = epRel.split("/").filter(Boolean);
          if (
            parts.length >= 2 &&
            parts[parts.length - 1] === targetFilename &&
            parts[parts.length - 2].toLowerCase() === rawSeasonCf
          ) {
            return { episodeRelPath: ep.rel_path, seasonName };
          }
        }
      }
    }
    return { episodeRelPath: null, seasonName: null };
  }

  if (targetFilename) {
    const ascKeys = Object.keys(seasons).sort(compareSeasonAsc);
    for (const seasonName of ascKeys) {
      const ep = seasons[seasonName].find((item) => item.filename === targetFilename);
      if (ep) {
        return { episodeRelPath: ep.rel_path, seasonName };
      }
    }
  }

  return { episodeRelPath: null, seasonName: null };
}

import { Song } from './models';

export const NOTE_NAMES = ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'];

export const noteName = (m: number): string => NOTE_NAMES[m % 12] + (Math.floor(m / 12) - 1);

/** 83.4 -> "1:23" */
export const clockTime = (s: number): string => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

/** Song length for cards; empty when unknown. */
export const duration = (s?: number): string =>
  s ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}` : '';

const ARTIST_SEPARATOR = /\s[-–—|]\s/; // "Artist - Song": the uploader may not be the artist

/** Drop "(Official Video)", "[4K]", "lyrics" and other video-title noise. */
const cleanTitle = (t: string): string =>
  t
    .replace(/[([{][^)\]}]*[)\]}]/g, ' ')
    .replace(/\b(official|music|lyric|lyrics|video|audio|visualizer|hd|hq|4k|remaster(ed)?|live)\b/gi, ' ')
    .replace(/[-–—|:]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();

/** "Rick Astley - Never Gonna Give You Up (Official Video) [4K]" -> "Rick Astley Never Gonna Give You Up" */
export function searchTerms(song: Pick<Song, 'title' | 'artist'>): string {
  const title = String(song.title || '');
  const t = cleanTitle(title);
  if (!ARTIST_SEPARATOR.test(title) && song.artist && !t.toLowerCase().includes(song.artist.toLowerCase()))
    return `${song.artist} ${t}`;
  return t;
}

/** Just the song's name: "TOOL - Schism (Official Video)" -> "Schism" (for sites that search by song). */
export function songName(song: Pick<Song, 'title'>): string {
  const parts = String(song.title || '').split(ARTIST_SEPARATOR);
  return cleanTitle(parts.length > 1 ? parts.slice(1).join(' ') : parts[0]);
}

export const songsterrUrl = (song: Song): string =>
  `https://www.songsterr.com/?pattern=${encodeURIComponent(searchTerms(song))}`;

// BigBassTabs' search matches song names only ("Tool Schism" finds nothing, "Schism" lists every version)
export const bigBassTabsUrl = (song: Song): string =>
  `https://www.bigbasstabs.com/search.html?search=${encodeURIComponent(songName(song))}&type=songs`;

// type 500 = Guitar Pro files on Ultimate Guitar
export const ultimateGuitarUrl = (song: Song): string =>
  `https://www.ultimate-guitar.com/search.php?search_type=title&type=500&value=${encodeURIComponent(searchTerms(song))}`;

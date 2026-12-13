import { Song } from './models';

export const NOTE_NAMES = ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'];

export const noteName = (m: number): string => NOTE_NAMES[m % 12] + (Math.floor(m / 12) - 1);

/** 83.4 -> "1:23" */
export const clockTime = (s: number): string => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

/** Song length for cards; empty when unknown. */
export const duration = (s?: number): string =>
  s ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}` : '';

/** "Rick Astley - Never Gonna Give You Up (Official Video) [4K]" -> "Rick Astley Never Gonna Give You Up" */
export function searchTerms(song: Pick<Song, 'title' | 'artist'>): string {
  const title = String(song.title || '');
  const hasArtist = /\s[-–—|]\s/.test(title); // "Artist - Song": the uploader may not be the artist
  let t = title
    .replace(/[([{][^)\]}]*[)\]}]/g, ' ')
    .replace(/\b(official|music|lyric|lyrics|video|audio|visualizer|hd|hq|4k|remaster(ed)?|live)\b/gi, ' ')
    .replace(/[-–—|:]+/g, ' ');
  if (!hasArtist && song.artist && !t.toLowerCase().includes(song.artist.toLowerCase())) t = `${song.artist} ${t}`;
  return t.replace(/\s+/g, ' ').trim();
}

export const songsterrUrl = (song: Song): string =>
  `https://www.songsterr.com/?pattern=${encodeURIComponent(searchTerms(song))}`;

// type 500 = Guitar Pro files on Ultimate Guitar
export const ultimateGuitarUrl = (song: Song): string =>
  `https://www.ultimate-guitar.com/search.php?search_type=title&type=500&value=${encodeURIComponent(searchTerms(song))}`;

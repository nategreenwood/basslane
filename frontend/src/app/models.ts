export type SongStatus = 'queued' | 'processing' | 'done' | 'error';
export type AudioKind = 'mix' | 'backing' | 'bass';

/** Where the song's picture comes from: the YouTube video it was downloaded from, or an uploaded video file. */
export type VideoSource = { kind: 'youtube'; id: string } | { kind: 'file'; url: string };

export interface Song {
  id: string;
  title: string;
  artist: string;
  status: SongStatus;
  stage: string;
  progress: number;
  error: string | null;
  updated?: number;
  sourceUrl?: string | null;
  thumbnail?: string;
  duration?: number;
  noteCount?: number;
  tempo?: number;
  chartSource?: 'audio' | 'tab';
  tabMatch?: number | null;
  tabShift?: number | null;
  tabTrackName?: string | null;
  tabError?: string | null;
  video?: VideoSource | null;
}

export interface Note {
  t: number;
  d: number;
  midi: number;
  string: number;
  fret: number;
}

export interface Tuning {
  name?: string;
  names: string[];
  midi: number[];
}

export interface Chart {
  title?: string;
  artist?: string;
  source?: 'audio' | 'tab';
  tabTrack?: string;
  tempo: number;
  duration: number;
  notes: Note[];
  beats: number[];
  beatBar?: number[];
  beatNum?: number[];
  downbeatPhase: number;
  beatsPerBar?: number;
  tuning: Tuning;
  audio: Record<AudioKind, string>;
}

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
  /** an imported tab (Guitar Pro file or text tab) is lined up and saved next to the auto chart */
  hasTab?: boolean;
  tabKind?: 'gp' | 'text' | null;
  tabLabel?: string | null;
  /** Guitar Pro versions tried from a guitarprotabs.org song page, with how well each fit */
  tabVersions?: TabVersion[] | null;
  tabUrl?: string | null;
  tabOffset?: number | null;
  compare?: ChartComparison | null;
  /** share of each chart's notes whose pitch is the strongest in the recording while they sound */
  agreeTab?: number | null;
  agreeAuto?: number | null;
}

/** How the auto chart compares with the imported tab (the tab is the reference). */
export interface ChartComparison {
  refNotes: number;
  testNotes: number;
  found: number;
  /** tab notes whose pitch the recording confirms, and the share of those the auto chart found */
  heardNotes?: number;
  foundHeard?: number;
  extra: number;
  f1: number;
  octaveOff: number;
  wrongPitch: number;
  missed: number;
  samePlace: number;
  medianOffsetMs: number | null;
}

export type ChartSource = 'audio' | 'tab';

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

export interface TabVersion {
  name: string;
  url: string;
  downloads: number;
  format: string;
  /** share of its notes that match the recording; absent when the file couldn't be read */
  agree?: number;
  track?: string;
  error?: string;
}

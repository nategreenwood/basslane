import { Component, OnDestroy, OnInit, inject, signal } from '@angular/core';
import { Api } from '../api.service';
import { Song } from '../models';
import { SongHeader } from '../song-header.service';
import { SongCard } from './song-card';

@Component({
  selector: 'app-library',
  imports: [SongCard],
  templateUrl: './library.html',
})
export class Library implements OnInit, OnDestroy {
  private readonly api = inject(Api);
  private readonly header = inject(SongHeader);
  private timer: ReturnType<typeof setInterval> | undefined;
  private lastSnapshot = '';

  protected readonly songs = signal<Song[]>([]);
  protected readonly loaded = signal(false);
  protected readonly error = signal('');
  protected readonly dragging = signal(false);
  protected readonly url = signal('');
  /** a Guitar Pro tab to import with the next song added */
  protected readonly tabFile = signal<File | null>(null);

  ngOnInit(): void {
    this.header.hide();
    this.refresh();
    this.timer = setInterval(() => this.refresh(), 2000);
  }

  ngOnDestroy(): void {
    clearInterval(this.timer);
  }

  async refresh(): Promise<void> {
    let songs: Song[];
    try {
      songs = await this.api.songs();
    } catch (e) {
      this.error.set(`Can't reach the BassLane server: ${(e as Error).message}`);
      return;
    }
    if (this.error().startsWith("Can't reach")) this.error.set('');
    // only replace the list when something besides the timestamps changed
    const snapshot = JSON.stringify(songs.map(({ updated, ...rest }) => rest));
    if (snapshot !== this.lastSnapshot) {
      this.lastSnapshot = snapshot;
      this.songs.set(songs);
    }
    this.loaded.set(true);
  }

  protected async submitUrl(ev: Event): Promise<void> {
    ev.preventDefault();
    const url = this.url().trim();
    if (!url) {
      this.error.set('Paste a link first, or choose a file.');
      return;
    }
    await this.add({ url });
    if (!this.error()) this.url.set('');
  }

  protected async chooseFile(ev: Event): Promise<void> {
    const input = ev.target as HTMLInputElement;
    const f = input.files?.[0];
    input.value = '';
    if (f) await this.add({ file: f });
  }

  protected chooseTab(ev: Event): void {
    const input = ev.target as HTMLInputElement;
    const f = input.files?.[0];
    input.value = '';
    if (f) this.setTab(f);
  }

  private setTab(f: File): void {
    if (!isTabFile(f)) {
      this.error.set('Choose a Guitar Pro file (.gp5, .gp4 or .gp3).');
      return;
    }
    this.error.set('');
    this.tabFile.set(f);
  }

  protected onDragOver(ev: DragEvent): void {
    ev.preventDefault();
    this.dragging.set(true);
  }

  protected async onDrop(ev: DragEvent): Promise<void> {
    ev.preventDefault();
    this.dragging.set(false);
    // drop a song and a tab together, or either one on its own (a dropped tab waits for the song)
    const files = [...(ev.dataTransfer?.files ?? [])];
    const tab = files.find(isTabFile);
    const song = files.find((f) => !isTabFile(f));
    if (tab) this.setTab(tab);
    if (song) await this.add({ file: song });
  }

  private async add(source: { url: string } | { file: File }): Promise<void> {
    this.error.set('');
    try {
      await this.api.addSong(source, this.tabFile());
      this.tabFile.set(null);
      await this.refresh();
    } catch (e) {
      this.error.set((e as Error).message);
    }
  }
}

const isTabFile = (f: File): boolean => /\.(gp[345x]?)$/i.test(f.name);

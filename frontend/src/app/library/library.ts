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
    await this.add(() => this.api.addUrl(url));
    if (!this.error()) this.url.set('');
  }

  protected async chooseFile(ev: Event): Promise<void> {
    const input = ev.target as HTMLInputElement;
    const f = input.files?.[0];
    input.value = '';
    if (f) await this.add(() => this.api.addFile(f));
  }

  protected onDragOver(ev: DragEvent): void {
    ev.preventDefault();
    this.dragging.set(true);
  }

  protected async onDrop(ev: DragEvent): Promise<void> {
    ev.preventDefault();
    this.dragging.set(false);
    const f = ev.dataTransfer?.files[0];
    if (f) await this.add(() => this.api.addFile(f));
  }

  private async add(call: () => Promise<Song>): Promise<void> {
    this.error.set('');
    try {
      await call();
      await this.refresh();
    } catch (e) {
      this.error.set((e as Error).message);
    }
  }
}

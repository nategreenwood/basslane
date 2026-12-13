import { Component, computed, inject, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Api } from '../api.service';
import { duration, songsterrUrl, ultimateGuitarUrl } from '../format';
import { Song } from '../models';

@Component({
  selector: 'app-song-card',
  imports: [RouterLink],
  host: { class: 'song' },
  template: `
    @let s = song();
    <div class="thumb" [style.background-image]="s.thumbnail ? 'url(' + s.thumbnail + ')' : null"></div>
    <div class="body">
      <div class="title">{{ s.title }}</div>
      <div class="meta">{{ meta() }}</div>
      @if (busy()) {
        <div class="meta">{{ s.stage }}…</div>
        <div class="bar"><div [style.width.%]="(s.progress || 0) * 100"></div></div>
      }
      @if (s.status === 'error') {
        <div class="err">{{ s.error }}</div>
      }
      @if (s.status === 'done') {
        <div class="meta chart-src" [class.tab]="s.chartSource === 'tab'">{{ chartLine() }}</div>
      }
      @if (s.tabError && !busy()) {
        <div class="err">Tab: {{ s.tabError }}</div>
      }
      <div class="actions">
        @if (s.status === 'done') {
          <a class="button primary" [routerLink]="['/song', s.id]">Practice</a>
        }
        @if (s.status === 'error') {
          <button (click)="run(api.retry(s.id))">Retry</button>
        }
        @if (!busy()) {
          <button (click)="remove()">Delete</button>
        }
      </div>
      @if (s.status === 'done') {
        <div class="tab-row">
          <span>Find tab:</span>
          <a [href]="songsterr()" target="_blank" rel="noopener">Songsterr</a>
          <a [href]="ultimateGuitar()" target="_blank" rel="noopener">Ultimate Guitar</a>
          <label class="link-btn" title="Guitar Pro file (.gp5, .gp4, .gp3)"
            >Import tab
            <input type="file" accept=".gp5,.gp4,.gp3,.gp,.gpx" hidden (change)="importTab($event)" />
          </label>
          @if (s.chartSource === 'tab') {
            <button class="link-btn" (click)="run(api.removeTab(s.id))">Use auto chart</button>
          }
        </div>
      }
    </div>
  `,
})
export class SongCard {
  protected readonly api = inject(Api);
  readonly song = input.required<Song>();
  readonly changed = output<void>();

  protected readonly busy = computed(() => ['queued', 'processing'].includes(this.song().status));
  protected readonly songsterr = computed(() => songsterrUrl(this.song()));
  protected readonly ultimateGuitar = computed(() => ultimateGuitarUrl(this.song()));

  protected readonly meta = computed(() => {
    const s = this.song();
    return [s.artist, duration(s.duration), s.tempo ? `${Math.round(s.tempo)} BPM` : '', s.noteCount ? `${s.noteCount} notes` : '']
      .filter(Boolean)
      .join(' · ');
  });

  protected readonly chartLine = computed(() => {
    const s = this.song();
    if (s.chartSource !== 'tab') return 'Chart: worked out from the audio';
    const track = s.tabTrackName ? ` (${s.tabTrackName})` : '';
    const match = s.tabMatch != null ? `, ${Math.round(s.tabMatch * 100)}% of notes matched to the recording` : '';
    const n = Math.abs(s.tabShift || 0);
    const shift = n ? `, recording is ${n} semitone${n > 1 ? 's' : ''} ${s.tabShift! < 0 ? 'lower' : 'higher'} than the tab` : '';
    return `Chart: imported tab${track}${match}${shift}`;
  });

  protected async run(call: Promise<unknown>): Promise<void> {
    try {
      await call;
    } catch (e) {
      alert((e as Error).message);
    }
    this.changed.emit();
  }

  protected importTab(ev: Event): void {
    const input = ev.target as HTMLInputElement;
    const f = input.files?.[0];
    input.value = '';
    if (f) this.run(this.api.importTab(this.song().id, f));
  }

  protected remove(): void {
    if (confirm(`Delete "${this.song().title}" and its audio from this PC?`)) this.run(this.api.remove(this.song().id));
  }
}

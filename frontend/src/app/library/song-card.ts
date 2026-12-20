import { Component, computed, inject, input, output, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Api } from '../api.service';
import { bigBassTabsUrl, duration, guitarProTabsUrl } from '../format';
import { ChartSource, Song } from '../models';

const pct = (x: number | null | undefined) => (x == null ? '–' : `${Math.round(x * 100)}%`);

@Component({
  selector: 'app-song-card',
  imports: [RouterLink],
  host: { class: 'song' },
  template: `
    @let s = song();
    <div
      class="thumb"
      [style.background-image]="s.thumbnail ? 'url(' + s.thumbnail + ')' : null"
    ></div>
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
        @if (s.hasTab) {
          <div class="tab-box">
            <div class="seg" role="group" aria-label="Chart to practise with">
              <span>Practise with:</span>
              <button [class.on]="s.chartSource === 'tab'" (click)="useChart('tab')">
                The tab
              </button>
              <button [class.on]="s.chartSource !== 'tab'" (click)="useChart('audio')">
                Auto chart
              </button>
            </div>
            @if (s.compare; as c) {
              <div
                class="compare"
                title="Notes count as the same when they start within 80 ms of each other"
              >
                <!-- Each ";" is glued to a word, so how the formatter breaks lines can't add a space before it. -->
                The auto chart has <b>{{ pct(c.found) }}</b> of the tab's {{ c.refNotes }} notes{{
                  c.foundHeard == null ? ';' : ''
                }}
                @if (c.foundHeard != null) {
                  (<b>{{ pct(c.foundHeard) }}</b> of the {{ c.heardNotes }} the recording confirms);
                }
                {{ pct(c.extra) }} of its {{ c.testNotes }} notes aren't in the tab.
                @if (s.agreeTab != null) {
                  <br />Notes that match the recording: tab <b>{{ pct(s.agreeTab) }}</b>, auto chart
                  <b>{{ pct(s.agreeAuto) }}</b>.
                }
              </div>
            }
            @if (s.tabVersions && s.tabVersions.length > 1) {
              <div class="versions">
                Tried {{ s.tabVersions.length }} versions and kept the one that fits this recording
                best:
                <ul>
                  @for (v of s.tabVersions; track v.url) {
                    <li [class.kept]="v.url === s.tabUrl">
                      <a [href]="v.url" target="_blank" rel="noopener">{{ v.name }}</a>
                      @if (v.agree != null) {
                        {{ pct(v.agree) }} match
                      } @else {
                        <span class="fine">couldn't be read</span>
                      }
                      <span class="fine">· {{ v.downloads.toLocaleString() }} downloads</span>
                    </li>
                  }
                </ul>
              </div>
            }
            <div class="tab-actions">
              @if (s.tabUrl) {
                <a [href]="s.tabUrl" target="_blank" rel="noopener">Open the tab page</a>
              }
              <button class="link-btn" (click)="run(api.removeTab(s.id))">Remove tab</button>
            </div>
          </div>
        }

        <div class="tab-row">
          <span>{{ s.hasTab ? 'Replace tab:' : 'Find tab:' }}</span>
          <a
            [href]="guitarProTabs()"
            target="_blank"
            rel="noopener"
            title="Guitar Pro files: copy the song page's address into 'Tab from a link'"
            >GuitarProTabs</a
          >
          <a
            [href]="bigBassTabs()"
            target="_blank"
            rel="noopener"
            title="Free text bass tabs: copy a tab page's address into 'Tab from a link'"
            >BigBassTabs</a
          >
          <button class="link-btn" [class.active]="linkOpen()" (click)="linkOpen.set(!linkOpen())">
            Tab from a link
          </button>
          <label class="link-btn" title="Guitar Pro file (.gp5, .gp4, .gp3)"
            >Guitar Pro file
            <input
              type="file"
              accept=".gp5,.gp4,.gp3,.gp,.gpx"
              hidden
              (change)="importFile($event)"
            />
          </label>
        </div>

        @if (linkOpen()) {
          <form class="tab-link" (submit)="submitLink($event)">
            <input
              type="url"
              placeholder="https://guitarprotabs.org/songs/… or https://www.bigbasstabs.com/…"
              [value]="linkUrl()"
              (input)="linkUrl.set($any($event.target).value)"
            />
            <button type="submit" class="primary" [disabled]="!linkUrl().trim()">
              Use this tab
            </button>
          </form>
          <details class="paste">
            <summary>…or paste the tab text</summary>
            <textarea
              rows="6"
              placeholder="G|-----------------|&#10;D|--5h7--7---5-----|&#10;A|-------------7---|&#10;E|-0---------------|"
              [value]="pasted()"
              (input)="pasted.set($any($event.target).value)"
            ></textarea>
            <button [disabled]="!pasted().trim()" (click)="submitText()">Use pasted tab</button>
          </details>
          <p class="fine">
            A GuitarProTabs song page: BassLane downloads the most popular versions that have a bass
            track (up to 4), lines each up with this recording and keeps the best fit. Or a text
            bass tab from a public page (BigBassTabs, Ultimate Guitar "Bass Tabs" and most sites
            that show the tab as plain text). The auto chart is kept too.
          </p>
        }
      }
    </div>
  `,
})
export class SongCard {
  protected readonly api = inject(Api);
  readonly song = input.required<Song>();
  readonly changed = output<void>();
  protected readonly pct = pct;

  protected readonly linkOpen = signal(false);
  protected readonly linkUrl = signal('');
  protected readonly pasted = signal('');

  protected readonly busy = computed(() => ['queued', 'processing'].includes(this.song().status));
  protected readonly guitarProTabs = computed(() => guitarProTabsUrl(this.song()));
  protected readonly bigBassTabs = computed(() => bigBassTabsUrl(this.song()));

  protected readonly meta = computed(() => {
    const s = this.song();
    return [
      s.artist,
      duration(s.duration),
      s.tempo ? `${Math.round(s.tempo)} BPM` : '',
      s.noteCount ? `${s.noteCount} notes` : '',
    ]
      .filter(Boolean)
      .join(' · ');
  });

  protected readonly chartLine = computed(() => {
    const s = this.song();
    if (s.chartSource !== 'tab')
      return s.hasTab
        ? 'Chart: worked out from the audio (tab kept)'
        : 'Chart: worked out from the audio';
    const from = s.tabLabel || s.tabTrackName;
    const parts = [`Chart: tab${from ? ` from ${from}` : ''}`];
    if (s.tabMatch != null) parts.push(`${pct(s.tabMatch)} of notes locked to a pluck`);
    const n = Math.abs(s.tabShift || 0);
    if (n)
      parts.push(
        `recording is ${n} semitone${n > 1 ? 's' : ''} ${s.tabShift! < 0 ? 'lower' : 'higher'} than the tab`,
      );
    if (s.tabOffset)
      parts.push(
        `the tab's timestamps are ${Math.abs(Math.round(s.tabOffset))} s ${s.tabOffset > 0 ? 'later' : 'earlier'} in this recording`,
      );
    return parts.join(', ');
  });

  protected async run(call: Promise<unknown>): Promise<void> {
    try {
      await call;
    } catch (e) {
      alert((e as Error).message);
    }
    this.changed.emit();
  }

  protected useChart(source: ChartSource): void {
    if ((this.song().chartSource === 'tab') !== (source === 'tab'))
      this.run(this.api.setChart(this.song().id, source));
  }

  protected importFile(ev: Event): void {
    const input = ev.target as HTMLInputElement;
    const f = input.files?.[0];
    input.value = '';
    if (f) this.run(this.api.importTab(this.song().id, f));
  }

  protected submitLink(ev: Event): void {
    ev.preventDefault();
    const url = this.linkUrl().trim();
    if (!url) return;
    this.linkOpen.set(false);
    this.linkUrl.set('');
    this.run(this.api.importTabText(this.song().id, { url }));
  }

  protected submitText(): void {
    const text = this.pasted();
    this.linkOpen.set(false);
    this.pasted.set('');
    this.run(this.api.importTabText(this.song().id, { text }));
  }

  protected remove(): void {
    if (confirm(`Delete "${this.song().title}" and its audio from this PC?`))
      this.run(this.api.remove(this.song().id));
  }
}

import { Injectable } from '@angular/core';
import { Chart, ChartSource, Song } from './models';

/** Thin wrapper over the local BassLane server's JSON API. */
@Injectable({ providedIn: 'root' })
export class Api {
  private async req<T>(path: string, opts?: RequestInit): Promise<T> {
    const res = await fetch(path, opts);
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error((body as { detail?: string }).detail || res.statusText);
    return body as T;
  }

  songs(): Promise<Song[]> {
    return this.req('/api/songs');
  }

  song(id: string): Promise<Song> {
    return this.req(`/api/songs/${id}`);
  }

  /** The active chart, or a specific one: the auto chart or the imported tab. */
  async chart(id: string, which: 'active' | ChartSource = 'active'): Promise<Chart> {
    const file = which === 'active' ? 'chart.json' : which === 'tab' ? 'chart_tab.json' : 'chart_auto.json';
    // Charts are rewritten in place (Retry, switching charts), and the server sends no cache headers,
    // so always revalidate: an unchanged file comes back as a cheap 304.
    const chart = await this.req<Chart>(`/media/${id}/${file}`, { cache: 'no-cache' });
    chart.notes.sort((a, b) => a.t - b.t);
    return chart;
  }

  /** Make the auto chart or the imported tab the one practice opens. */
  setChart(id: string, source: ChartSource): Promise<Song> {
    const fd = new FormData();
    fd.append('source', source);
    return this.req(`/api/songs/${id}/chart`, { method: 'POST', body: fd });
  }

  /** A text tab: a link to a public tab page, or the tab pasted in. */
  importTabText(id: string, input: { url?: string; text?: string }): Promise<Song> {
    const fd = new FormData();
    if (input.url) fd.append('url', input.url);
    if (input.text) fd.append('text', input.text);
    return this.req(`/api/songs/${id}/tab/text`, { method: 'POST', body: fd });
  }

  addUrl(url: string): Promise<Song> {
    const fd = new FormData();
    fd.append('url', url);
    return this.req('/api/songs', { method: 'POST', body: fd });
  }

  addFile(file: File): Promise<Song> {
    const fd = new FormData();
    fd.append('file', file);
    return this.req('/api/songs', { method: 'POST', body: fd });
  }

  retry(id: string): Promise<Song> {
    return this.req(`/api/songs/${id}/retry`, { method: 'POST' });
  }

  importTab(id: string, file: File): Promise<Song> {
    const fd = new FormData();
    fd.append('file', file);
    return this.req(`/api/songs/${id}/tab`, { method: 'POST', body: fd });
  }

  removeTab(id: string): Promise<Song> {
    return this.req(`/api/songs/${id}/tab/remove`, { method: 'POST' });
  }

  remove(id: string): Promise<unknown> {
    return this.req(`/api/songs/${id}`, { method: 'DELETE' });
  }
}

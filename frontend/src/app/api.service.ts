import { Injectable } from '@angular/core';
import { Chart, Song } from './models';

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

  async chart(id: string): Promise<Chart> {
    const chart = await this.req<Chart>(`/media/${id}/chart.json`);
    chart.notes.sort((a, b) => a.t - b.t);
    return chart;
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

import { Injectable, signal } from '@angular/core';

/** The song title and details shown in the top bar while practising. */
@Injectable({ providedIn: 'root' })
export class SongHeader {
  readonly title = signal('');
  readonly sub = signal('');
  readonly visible = signal(false);

  show(title: string, sub: string): void {
    this.title.set(title);
    this.sub.set(sub);
    this.visible.set(true);
  }

  hide(): void {
    this.visible.set(false);
  }
}

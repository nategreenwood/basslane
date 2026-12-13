import { Component, inject } from '@angular/core';
import { RouterLink, RouterOutlet } from '@angular/router';
import { SongHeader } from './song-header.service';

@Component({
  selector: 'app-root',
  imports: [RouterOutlet, RouterLink],
  template: `
    <header class="topbar">
      <a class="brand" routerLink="/">Bass<span>Lane</span></a>
      @if (header.visible()) {
        <div class="song-header">
          <div class="song-title">{{ header.title() }}</div>
          <div class="song-sub">{{ header.sub() }}</div>
        </div>
      }
    </header>
    <router-outlet />
  `,
})
export class App {
  protected readonly header = inject(SongHeader);
}

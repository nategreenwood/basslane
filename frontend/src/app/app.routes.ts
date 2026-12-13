import { Routes } from '@angular/router';
import { Library } from './library/library';

export const routes: Routes = [
  { path: '', component: Library },
  { path: 'song/:id', loadComponent: () => import('./practice/practice').then((m) => m.Practice) },
  { path: '**', redirectTo: '' },
];

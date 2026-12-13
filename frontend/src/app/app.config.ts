import { ApplicationConfig, provideBrowserGlobalErrorListeners } from '@angular/core';
import { provideRouter, withComponentInputBinding, withHashLocation } from '@angular/router';
import { routes } from './app.routes';

export const appConfig: ApplicationConfig = {
  providers: [
    provideBrowserGlobalErrorListeners(),
    // hash URLs (#/song/<id>) keep working when the Python server serves the built files as plain static files
    provideRouter(routes, withHashLocation(), withComponentInputBinding()),
  ],
};

import { APP_INITIALIZER, Provider } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';
import { AppConfigService, AppRuntimeConfig } from './app-config.service';

/**
 * Fetches `app-config.json` before the app bootstraps so the API base URL
 * is known by the time the first request goes out. Failure is non-fatal —
 * the build-time defaults in AppConfigService stay in effect.
 */
export function provideAppConfig(): Provider {
  return {
    provide: APP_INITIALIZER,
    multi: true,
    deps: [HttpClient, AppConfigService],
    useFactory: (http: HttpClient, cfg: AppConfigService) => async () => {
      try {
        const loaded = await firstValueFrom(
          http.get<Partial<AppRuntimeConfig>>('app-config.json'),
        );
        cfg.set(loaded);
      } catch {
        // Keep defaults — logged softly so deploys without the file still work.
        console.warn('[config] app-config.json not found, using build-time defaults');
      }
    },
  };
}

import { Injectable } from '@angular/core';
import { environment } from '../../../environments/environment';

export interface AppRuntimeConfig {
  apiBaseUrl: string;
}

/**
 * Single source of truth for environment-specific settings, mirroring the
 * old `frontend/js/config.js`. Values are loaded once at app startup from
 * `app-config.json` (see config.initializer.ts); if that file is missing
 * or unreachable we fall back to the build-time `environment` values.
 */
@Injectable({ providedIn: 'root' })
export class AppConfigService {
  private config: AppRuntimeConfig = {
    apiBaseUrl: environment.apiBaseUrl,
  };

  set(cfg: Partial<AppRuntimeConfig>): void {
    this.config = { ...this.config, ...cfg };
  }

  get apiBaseUrl(): string {
    return this.config.apiBaseUrl;
  }
}

/**
 * Local development build-time defaults (used by `ng serve` and
 * `ng build --configuration development`). Production builds swap this
 * file for environment.production.ts via fileReplacements in angular.json.
 *
 * These are only the fallback — the real values are loaded at runtime from
 * `app-config.json` by AppConfigService (see core/config/).
 */
export const environment = {
  production: false,
  apiBaseUrl: 'http://localhost:8000/api',
};

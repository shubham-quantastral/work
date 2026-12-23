/**
 * Production build-time defaults (used by `ng build`, the default
 * configuration, and the Docker image). Replaces environment.ts via
 * fileReplacements in angular.json.
 *
 * Still only the fallback — the Docker image regenerates `app-config.json`
 * at container start from FRONTEND_API_BASE_URL, and that value wins.
 */
export const environment = {
  production: true,
  // API is served on the same host by the host nginx (/api → Django).
  apiBaseUrl: '/api',
};

import { HttpInterceptorFn, HttpErrorResponse } from '@angular/common/http';
import { inject } from '@angular/core';
import { catchError, throwError } from 'rxjs';
import { AuthService } from '../services/auth.service';

/**
 * Injects the JWT bearer token and force-logs-out on 401 — same contract as
 * the old ApiService.fetchWithAuth() in js/api.js. The runtime config file
 * (app-config.json) is fetched relative and carries no token.
 */
export const authInterceptor: HttpInterceptorFn = (req, next) => {
  const auth = inject(AuthService);
  const token = auth.accessToken;

  const isConfig = req.url.endsWith('app-config.json');
  const authedReq =
    token && !isConfig
      ? req.clone({ setHeaders: { Authorization: `Bearer ${token}` } })
      : req;

  return next(authedReq).pipe(
    catchError((err: HttpErrorResponse) => {
      if (err.status === 401 && !isConfig) {
        console.warn('Token expired! Redirecting to login.');
        auth.logout();
      }
      return throwError(() => normalizeError(err));
    }),
  );
};

function normalizeError(err: HttpErrorResponse): Error {
  const body = err.error;
  let message: string | undefined;
  if (body && typeof body === 'object') {
    message = body.error || body.detail || body.message;
    if (!message) {
      try {
        message = JSON.stringify(body);
      } catch {
        message = undefined;
      }
    }
  } else if (typeof body === 'string' && body.trim()) {
    message = `${err.status} ${err.statusText || ''} on ${err.url}`.trim();
  }
  return new Error(message || `HTTP ${err.status}`);
}

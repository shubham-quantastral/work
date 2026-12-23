import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { map, catchError, of } from 'rxjs';
import { AuthService } from '../services/auth.service';

/**
 * Gate for the Account Holders / Logics admin pages — same
 * `profile.is_staff` check the old dashboard.html used to decide whether to
 * show those sidebar links at all.
 */
export const adminGuard: CanActivateFn = () => {
  const auth = inject(AuthService);
  const router = inject(Router);

  if (!auth.isLoggedIn) return router.createUrlTree(['/login']);

  return auth.loadProfile().pipe(
    map((profile) => (profile.is_staff ? true : router.createUrlTree(['/trade-reports']))),
    catchError(() => of(router.createUrlTree(['/login']))),
  );
};

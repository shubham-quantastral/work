import { Injectable, inject, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Router } from '@angular/router';
import { Observable, of, tap, shareReplay } from 'rxjs';
import { AppConfigService } from '../config/app-config.service';
import { LoginResponse, UserProfile } from '../models';

const ACCESS_KEY = 'access_token';
const REFRESH_KEY = 'refresh_token';

/**
 * Auth + current-user state. Replaces the old js/auth.js (login form logic)
 * and the profile bootstrap that lived at the top of js/app.js.
 */
@Injectable({ providedIn: 'root' })
export class AuthService {
  private http = inject(HttpClient);
  private config = inject(AppConfigService);
  private router = inject(Router);

  /** Current profile once loaded (null until /auth/me/ resolves). */
  readonly profile = signal<UserProfile | null>(null);

  private profile$?: Observable<UserProfile>;

  get accessToken(): string | null {
    return localStorage.getItem(ACCESS_KEY);
  }

  get isLoggedIn(): boolean {
    return !!this.accessToken;
  }

  get username(): string {
    return this.profile()?.username ?? 'anon';
  }

  login(username: string, password: string): Observable<LoginResponse> {
    return this.http
      .post<LoginResponse>(`${this.config.apiBaseUrl}/auth/login/`, { username, password })
      .pipe(
        tap((res) => {
          localStorage.setItem(ACCESS_KEY, res.access);
          localStorage.setItem(REFRESH_KEY, res.refresh);
          this.profile$ = undefined;
          this.profile.set(null);
        }),
      );
  }

  changePassword(oldPassword: string, newPassword: string, confirmPassword: string): Observable<unknown> {
    return this.http.post(`${this.config.apiBaseUrl}/auth/change-password/`, {
      old_password: oldPassword,
      new_password: newPassword,
      confirm_password: confirmPassword,
    });
  }

  /** Cached — safe to call from multiple guards/components. */
  loadProfile(): Observable<UserProfile> {
    if (!this.profile$) {
      this.profile$ = this.http
        .get<UserProfile>(`${this.config.apiBaseUrl}/auth/me/`)
        .pipe(
          tap((p) => this.profile.set(p)),
          shareReplay(1),
        );
    }
    return this.profile$;
  }

  logout(): void {
    localStorage.removeItem(ACCESS_KEY);
    localStorage.removeItem(REFRESH_KEY);
    this.profile$ = undefined;
    this.profile.set(null);
    this.router.navigate(['/login']);
  }
}

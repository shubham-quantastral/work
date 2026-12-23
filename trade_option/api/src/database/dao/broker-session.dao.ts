import { Inject, Injectable } from '@nestjs/common';
import type { Database } from 'better-sqlite3';
import { DATABASE_CONNECTION } from '../database.providers';

export interface BrokerSessionRow {
  id: 1;
  jwt_token: string;
  refresh_token: string;
  feed_token: string;
  client_code: string;
  generated_at: string;
  expires_at: string | null;
}

@Injectable()
export class BrokerSessionDao {
  constructor(@Inject(DATABASE_CONNECTION) private readonly db: Database) {}

  get(): BrokerSessionRow | undefined {
    return this.db.prepare(`SELECT * FROM broker_sessions WHERE id = 1`).get() as
      | BrokerSessionRow
      | undefined;
  }

  save(session: Omit<BrokerSessionRow, 'id'>): void {
    this.db
      .prepare(
        `INSERT INTO broker_sessions (id, jwt_token, refresh_token, feed_token, client_code, generated_at, expires_at)
         VALUES (1, @jwt_token, @refresh_token, @feed_token, @client_code, @generated_at, @expires_at)
         ON CONFLICT(id) DO UPDATE SET
           jwt_token = excluded.jwt_token,
           refresh_token = excluded.refresh_token,
           feed_token = excluded.feed_token,
           client_code = excluded.client_code,
           generated_at = excluded.generated_at,
           expires_at = excluded.expires_at`
      )
      .run(session);
  }
}

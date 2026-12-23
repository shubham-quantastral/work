import Database from 'better-sqlite3';
import * as fs from 'fs';
import * as path from 'path';
import { ConfigService } from '@nestjs/config';
import { Provider } from '@nestjs/common';

export const DATABASE_CONNECTION = 'DATABASE_CONNECTION';

export const databaseProviders: Provider[] = [
  {
    provide: DATABASE_CONNECTION,
    inject: [ConfigService],
    useFactory: (config: ConfigService): Database.Database => {
      const dbPath = path.resolve(process.cwd(), config.get<string>('dbPath')!);
      fs.mkdirSync(path.dirname(dbPath), { recursive: true });

      const db = new Database(dbPath);
      db.pragma('journal_mode = WAL');
      db.pragma('foreign_keys = ON');

      const schema = fs.readFileSync(path.join(__dirname, 'schema.sql'), 'utf-8');
      db.exec(schema);

      db.prepare(
        `INSERT INTO instrument_config (instrument, exchange, strike_step, is_active)
         VALUES (?, ?, ?, 1)
         ON CONFLICT(instrument) DO UPDATE SET exchange = excluded.exchange, strike_step = excluded.strike_step`
      ).run(config.get('instrument'), config.get('exchange'), config.get('strikeStep'));

      return db;
    },
  },
];

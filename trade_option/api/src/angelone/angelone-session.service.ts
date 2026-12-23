import { Injectable, Logger, OnModuleInit } from '@nestjs/common';
import { Interval } from '@nestjs/schedule';
import { ConfigService } from '@nestjs/config';
import { AngelOneClientService, AngelOneSessionTokens } from './angelone-client.service';
import { generateTotp } from './totp.util';
import { BrokerSessionDao } from '../database/dao/broker-session.dao';
import { SESSION_REFRESH_INTERVAL_MS } from '../config/constants';

@Injectable()
export class AngelOneSessionService implements OnModuleInit {
  private readonly logger = new Logger(AngelOneSessionService.name);
  private session: AngelOneSessionTokens | null = null;

  constructor(
    private readonly client: AngelOneClientService,
    private readonly config: ConfigService,
    private readonly brokerSessionDao: BrokerSessionDao
  ) {}

  async onModuleInit(): Promise<void> {
    await this.login();
  }

  private persist(tokens: AngelOneSessionTokens): void {
    this.brokerSessionDao.save({
      jwt_token: tokens.jwtToken,
      refresh_token: tokens.refreshToken,
      feed_token: tokens.feedToken,
      client_code: this.config.get<string>('angelOne.clientCode')!,
      generated_at: new Date().toISOString(),
      expires_at: null,
    });
  }

  async login(): Promise<void> {
    const totp = generateTotp(this.config.get<string>('angelOne.totpSecret')!);
    try {
      const tokens = await this.client.loginByPassword(totp);
      this.session = tokens;
      this.persist(tokens);
      this.logger.log('login OK');
    } catch (err) {
      this.logger.error(`login FAILED: ${err instanceof Error ? err.message : err}`);
      process.exit(1);
    }
  }

  @Interval(SESSION_REFRESH_INTERVAL_MS)
  async refresh(): Promise<void> {
    if (!this.session) {
      await this.login();
      return;
    }
    try {
      const tokens = await this.client.generateTokens(this.session.refreshToken);
      this.session = tokens;
      this.persist(tokens);
      this.logger.log('session refreshed');
    } catch (err) {
      this.logger.warn(
        `refresh failed, re-logging in: ${err instanceof Error ? err.message : err}`
      );
      await this.login();
    }
  }

  getJwtToken(): string {
    if (!this.session) throw new Error('Angel One session not initialized');
    return this.session.jwtToken;
  }

  getFeedToken(): string {
    if (!this.session) throw new Error('Angel One session not initialized');
    return this.session.feedToken;
  }
}

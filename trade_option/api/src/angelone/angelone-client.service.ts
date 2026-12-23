import { Injectable, Logger } from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import axios, { AxiosInstance } from 'axios';
import * as http from 'http';
import * as https from 'https';
import { ANGEL_ONE_BASE_URL, ANGEL_ONE_PATHS } from '../config/constants';

export interface AngelOneSessionTokens {
  jwtToken: string;
  refreshToken: string;
  feedToken: string;
}

const REQUEST_TIMEOUT_MS = 10_000;

@Injectable()
export class AngelOneClientService {
  private readonly logger = new Logger(AngelOneClientService.name);

  // Reused keep-alive connection to Angel One — buy/exit both fetch a fresh LTP
  // on the hot path, and without keepAlive each call pays a fresh TCP+TLS
  // handshake. A timeout also stops a slow/unresponsive Angel One call from
  // hanging the buy/exit request indefinitely.
  private readonly client: AxiosInstance = axios.create({
    baseURL: ANGEL_ONE_BASE_URL,
    timeout: REQUEST_TIMEOUT_MS,
    httpAgent: new http.Agent({ keepAlive: true }),
    httpsAgent: new https.Agent({ keepAlive: true }),
  });

  constructor(private readonly config: ConfigService) {}

  private baseHeaders(): Record<string, string> {
    return {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      'X-PrivateKey': this.config.get<string>('angelOne.apiKey')!,
      'X-ClientLocalIP': '127.0.0.1',
      'X-ClientPublicIP': '127.0.0.1',
      'X-MACAddress': '00:00:00:00:00:00',
      'X-UserType': 'USER',
      'X-SourceID': 'WEB',
    };
  }

  async loginByPassword(totp: string): Promise<AngelOneSessionTokens> {
    const res = await this.client.post(
      ANGEL_ONE_PATHS.loginByPassword,
      {
        clientcode: this.config.get<string>('angelOne.clientCode'),
        password: this.config.get<string>('angelOne.password'),
        totp,
      },
      { headers: this.baseHeaders() }
    );
    if (!res.data?.status) {
      throw new Error(
        `Angel One login failed: ${res.data?.message ?? 'unknown error'} (${res.data?.errorcode ?? ''})`
      );
    }
    return res.data.data as AngelOneSessionTokens;
  }

  async generateTokens(refreshToken: string): Promise<AngelOneSessionTokens> {
    const res = await this.client.post(
      ANGEL_ONE_PATHS.generateTokens,
      { refreshToken },
      { headers: this.baseHeaders() }
    );
    if (!res.data?.status) {
      throw new Error(`Angel One token refresh failed: ${res.data?.message ?? 'unknown error'}`);
    }
    return res.data.data as AngelOneSessionTokens;
  }

  async getLtpData(
    jwtToken: string,
    exchange: string,
    tradingsymbol: string,
    symboltoken: string
  ): Promise<number> {
    const res = await this.client.post(
      ANGEL_ONE_PATHS.getLtpData,
      { exchange, tradingsymbol, symboltoken },
      { headers: { ...this.baseHeaders(), Authorization: `Bearer ${jwtToken}` } }
    );
    if (!res.data?.status) {
      throw new Error(`Angel One LTP fetch failed: ${res.data?.message ?? 'unknown error'}`);
    }
    return Number(res.data.data.ltp);
  }
}

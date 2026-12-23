import { Injectable } from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { JwtService } from '@nestjs/jwt';
import * as bcrypt from 'bcrypt';

@Injectable()
export class AuthService {
  constructor(
    private readonly config: ConfigService,
    private readonly jwtService: JwtService
  ) {}

  login(username: string, password: string): string | null {
    if (username !== this.config.get<string>('adminUsername')) return null;
    if (!bcrypt.compareSync(password, this.config.get<string>('adminPasswordHash')!)) return null;

    return this.jwtService.sign({ sub: username });
  }
}

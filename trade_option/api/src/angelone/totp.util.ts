import { authenticator } from 'otplib';

export function generateTotp(secret: string): string {
  return authenticator.generate(secret);
}

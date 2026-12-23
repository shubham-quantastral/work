import * as Joi from 'joi';

export const envValidationSchema = Joi.object({
  PORT: Joi.number().default(4000),
  DB_PATH: Joi.string().default('./data/trades.sqlite'),

  JWT_SECRET: Joi.string().required(),
  JWT_EXPIRES_IN: Joi.string().default('12h'),
  ADMIN_USERNAME: Joi.string().required(),
  ADMIN_PASSWORD_HASH: Joi.string().required(),

  ANGELONE_API_KEY: Joi.string().required(),
  ANGELONE_CLIENT_CODE: Joi.string().required(),
  ANGELONE_PASSWORD: Joi.string().required(),
  ANGELONE_TOTP_SECRET: Joi.string().required(),

  INSTRUMENT: Joi.string().default('NIFTY'),
  EXCHANGE: Joi.string().default('NFO'),
  STRIKE_STEP: Joi.number().default(50),
});

export default () => ({
  port: parseInt(process.env['PORT'] ?? '4000', 10),
  dbPath: process.env['DB_PATH'] ?? './data/trades.sqlite',

  jwtSecret: process.env['JWT_SECRET']!,
  jwtExpiresIn: process.env['JWT_EXPIRES_IN'] ?? '12h',
  adminUsername: process.env['ADMIN_USERNAME']!,
  adminPasswordHash: process.env['ADMIN_PASSWORD_HASH']!,

  angelOne: {
    apiKey: process.env['ANGELONE_API_KEY']!,
    clientCode: process.env['ANGELONE_CLIENT_CODE']!,
    password: process.env['ANGELONE_PASSWORD']!,
    totpSecret: process.env['ANGELONE_TOTP_SECRET']!,
  },

  instrument: process.env['INSTRUMENT'] ?? 'NIFTY',
  exchange: process.env['EXCHANGE'] ?? 'NFO',
  strikeStep: parseInt(process.env['STRIKE_STEP'] ?? '50', 10),
});

import 'reflect-metadata';
import { NestFactory } from '@nestjs/core';
import { ValidationPipe } from '@nestjs/common';
import { WsAdapter } from '@nestjs/platform-ws';
import { ConfigService } from '@nestjs/config';
import { AppModule } from './app.module';
import { AngelOneSocketService } from './angelone/angelone-socket.service';

async function bootstrap() {
  const app = await NestFactory.create(AppModule);

  app.setGlobalPrefix('api');
  app.enableCors();
  app.useGlobalPipes(new ValidationPipe({ whitelist: true, transform: true }));
  app.useWebSocketAdapter(new WsAdapter(app));

  // app.init() runs every provider's onModuleInit (including
  // AngelOneSessionService's login — which process.exit(1)s on failure) —
  // NestFactory.create() alone does NOT run lifecycle hooks, only init()/listen() do.
  await app.init();

  // Explicit start (mirrors the previous Express app's index.ts) rather than
  // relying on cross-provider onModuleInit ordering for the live tick feed.
  app.get(AngelOneSocketService).connect();

  const config = app.get(ConfigService);
  const port = config.get<number>('port')!;

  await app.listen(port);
  console.log(`[api] listening on port ${port}`);
}

bootstrap();

CREATE TABLE IF NOT EXISTS demanda_subscriptions (id TEXT PRIMARY KEY, nome TEXT NOT NULL);
--> statement-breakpoint
CREATE TABLE IF NOT EXISTS demanda_envios(sub TEXT NOT NULL, item TEXT NOT NULL, versao TEXT NOT NULL, tentativas INTEGER NOT NULL DEFAULT 0, proxima INTEGER NOT NULL DEFAULT 0, aceite INTEGER, erro TEXT, PRIMARY KEY(sub,item,versao));
--> statement-breakpoint
CREATE TABLE IF NOT EXISTS demanda_respostas(chave TEXT PRIMARY KEY, assinatura TEXT NOT NULL, comando TEXT NOT NULL UNIQUE);

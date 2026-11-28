CREATE TABLE IF NOT EXISTS historico_expiracao (
  tipo TEXT NOT NULL,
  id TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  expira INTEGER NOT NULL,
  PRIMARY KEY (tipo,id)
);

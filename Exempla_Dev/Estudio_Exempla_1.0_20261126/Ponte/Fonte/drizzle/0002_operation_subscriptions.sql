CREATE TABLE operation_subscriptions (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  callback TEXT NOT NULL,
  secret TEXT NOT NULL,
  subscribed INTEGER NOT NULL,
  expires INTEGER NOT NULL,
  last_revision INTEGER NOT NULL DEFAULT 0,
  attempt_revision INTEGER NOT NULL DEFAULT 0,
  attempts INTEGER NOT NULL DEFAULT 0,
  next_attempt INTEGER NOT NULL DEFAULT 0
);

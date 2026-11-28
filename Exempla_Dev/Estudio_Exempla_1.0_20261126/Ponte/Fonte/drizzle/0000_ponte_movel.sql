CREATE TABLE bridge_state (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  updated INTEGER NOT NULL,
  status_json TEXT NOT NULL
);
--> statement-breakpoint
CREATE TABLE commands (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  args_json TEXT NOT NULL,
  state TEXT NOT NULL,
  created INTEGER NOT NULL,
  expires INTEGER NOT NULL,
  claimed INTEGER,
  finished INTEGER,
  result_json TEXT
);
--> statement-breakpoint
CREATE INDEX commands_pending ON commands(state, created);
--> statement-breakpoint
CREATE TABLE reviews (
  id TEXT PRIMARY KEY,
  command_id TEXT NOT NULL UNIQUE,
  episode TEXT NOT NULL,
  scope TEXT NOT NULL,
  gate TEXT NOT NULL,
  snapshot_hash TEXT NOT NULL,
  snapshot_json TEXT NOT NULL,
  files_json TEXT NOT NULL,
  state TEXT NOT NULL,
  created INTEGER NOT NULL,
  expires INTEGER NOT NULL,
  decision_command TEXT
);

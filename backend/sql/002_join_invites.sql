-- Applied once in the Supabase SQL editor, after 001_users.sql.
-- One-time queue invites. Only a SHA-256 hash of each link's token is stored.
BEGIN;

CREATE TABLE join_invites (
	id VARCHAR(64) NOT NULL,
	token_hash VARCHAR(64) NOT NULL,
	service_id VARCHAR(64) NOT NULL,
	created_by VARCHAR(64) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
	used_at TIMESTAMP WITH TIME ZONE,
	entry_id VARCHAR(64),
	PRIMARY KEY (id),
	UNIQUE (token_hash),
	CONSTRAINT chk_join_invites_used CHECK ((used_at IS NULL) = (entry_id IS NULL)),
	FOREIGN KEY(service_id) REFERENCES services (id) ON DELETE CASCADE
);

COMMIT;

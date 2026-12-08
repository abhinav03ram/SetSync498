CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS festivals (id TEXT PRIMARY KEY, name TEXT NOT NULL, location TEXT, start_date TEXT, end_date TEXT, timezone TEXT NOT NULL DEFAULT 'UTC');
-- group_id/created_by are NULL for the festival's published (seeded) rows, which every group sees.
-- A group-added row has group_id set and is visible to, and editable by, that group only.
CREATE TABLE IF NOT EXISTS stages (id TEXT PRIMARY KEY, festival_id TEXT NOT NULL REFERENCES festivals(id), name TEXT NOT NULL, location TEXT, group_id TEXT REFERENCES groups(id) ON DELETE CASCADE, created_by TEXT REFERENCES users(id));
CREATE TABLE IF NOT EXISTS artists (id TEXT PRIMARY KEY, name TEXT NOT NULL, spotify_id TEXT);
CREATE TABLE IF NOT EXISTS performances (id TEXT PRIMARY KEY, festival_id TEXT NOT NULL REFERENCES festivals(id), artist_id TEXT NOT NULL REFERENCES artists(id), stage_id TEXT NOT NULL REFERENCES stages(id), start_time TEXT NOT NULL, end_time TEXT NOT NULL, group_id TEXT REFERENCES groups(id) ON DELETE CASCADE, created_by TEXT REFERENCES users(id), CHECK(end_time > start_time));
CREATE TABLE IF NOT EXISTS groups (id TEXT PRIMARY KEY, name TEXT NOT NULL, festival_id TEXT NOT NULL REFERENCES festivals(id), creator_id TEXT NOT NULL REFERENCES users(id), created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS group_members (group_id TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE, user_id TEXT NOT NULL REFERENCES users(id), joined_at TEXT NOT NULL, PRIMARY KEY(group_id,user_id));
CREATE TABLE IF NOT EXISTS invitations (id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE, invited_user_id TEXT NOT NULL REFERENCES users(id), invited_by TEXT NOT NULL REFERENCES users(id), status TEXT NOT NULL CHECK(status IN ('pending','accepted','rejected')), created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS artist_preferences (id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE, user_id TEXT NOT NULL REFERENCES users(id), artist_id TEXT NOT NULL REFERENCES artists(id), priority TEXT NOT NULL CHECK(priority IN ('must_see','interested','skip')), UNIQUE(group_id,user_id,artist_id));
CREATE TABLE IF NOT EXISTS spotify_connections (user_id TEXT PRIMARY KEY REFERENCES users(id), token_data TEXT NOT NULL CHECK(json_valid(token_data)), updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS schedules (id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE, name TEXT NOT NULL, created_by TEXT NOT NULL REFERENCES users(id), created_at TEXT NOT NULL, is_active INTEGER NOT NULL DEFAULT 0 CHECK(is_active IN (0,1)), revision INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS schedule_options (id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE, schedule_id TEXT REFERENCES schedules(id), option_type TEXT NOT NULL, score REAL NOT NULL, details_json TEXT NOT NULL CHECK(json_valid(details_json)));
CREATE TABLE IF NOT EXISTS schedule_option_batches (group_id TEXT PRIMARY KEY REFERENCES groups(id) ON DELETE CASCADE, input_digest TEXT NOT NULL, option_ids TEXT NOT NULL CHECK(json_valid(option_ids)), diagnostics TEXT NOT NULL CHECK(json_valid(diagnostics)));
CREATE TABLE IF NOT EXISTS schedule_items (id TEXT PRIMARY KEY, schedule_id TEXT NOT NULL REFERENCES schedules(id) ON DELETE CASCADE, performance_id TEXT REFERENCES performances(id), user_id TEXT REFERENCES users(id), item_type TEXT NOT NULL CHECK(item_type IN ('performance','break','meetup')), start_time TEXT NOT NULL, end_time TEXT NOT NULL, break_name TEXT, break_location TEXT, marker TEXT, is_personal INTEGER NOT NULL DEFAULT 0 CHECK(is_personal IN (0,1)), CHECK(end_time > start_time));
CREATE TABLE IF NOT EXISTS personal_schedule_snapshots (
    schedule_id TEXT NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (schedule_id, user_id)
);
CREATE TABLE IF NOT EXISTS personal_schedule_revisions (
    id TEXT PRIMARY KEY,
    schedule_id TEXT NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    saved_at TEXT NOT NULL,
    changes_json TEXT NOT NULL CHECK(json_valid(changes_json))
);
CREATE INDEX IF NOT EXISTS idx_personal_revisions ON personal_schedule_revisions(schedule_id, user_id, saved_at DESC);

CREATE TABLE IF NOT EXISTS group_schedule_revisions (
    id TEXT PRIMARY KEY,
    schedule_id TEXT NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    saved_at TEXT NOT NULL,
    changes_json TEXT NOT NULL CHECK(json_valid(changes_json))
);
CREATE INDEX IF NOT EXISTS idx_group_revisions ON group_schedule_revisions(schedule_id, saved_at DESC);

CREATE TABLE IF NOT EXISTS scheduling_constraints (id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE, user_id TEXT REFERENCES users(id), type TEXT NOT NULL, parameters_json TEXT NOT NULL CHECK(json_valid(parameters_json)));
CREATE TABLE IF NOT EXISTS meetups (id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE, location TEXT NOT NULL, meetup_time TEXT NOT NULL, created_by TEXT NOT NULL REFERENCES users(id), status TEXT NOT NULL CHECK(status IN ('planned','cancelled','completed')));
CREATE TABLE IF NOT EXISTS meetup_responses (meetup_id TEXT NOT NULL REFERENCES meetups(id) ON DELETE CASCADE, user_id TEXT NOT NULL REFERENCES users(id), response TEXT NOT NULL CHECK(response IN ('yes','no','maybe')), PRIMARY KEY(meetup_id,user_id));
CREATE INDEX IF NOT EXISTS idx_stages_festival_id ON stages(festival_id);
CREATE INDEX IF NOT EXISTS idx_performances_festival_id ON performances(festival_id);
CREATE INDEX IF NOT EXISTS idx_performances_artist_id ON performances(artist_id);
CREATE INDEX IF NOT EXISTS idx_performances_stage_id ON performances(stage_id);
CREATE INDEX IF NOT EXISTS idx_groups_festival_id ON groups(festival_id);
CREATE INDEX IF NOT EXISTS idx_groups_creator_id ON groups(creator_id);
CREATE INDEX IF NOT EXISTS idx_group_members_group_id ON group_members(group_id);
CREATE INDEX IF NOT EXISTS idx_group_members_user_id ON group_members(user_id);
CREATE INDEX IF NOT EXISTS idx_invitations_group_id ON invitations(group_id);
CREATE INDEX IF NOT EXISTS idx_invitations_invited_user_id ON invitations(invited_user_id);
CREATE INDEX IF NOT EXISTS idx_invitations_invited_by ON invitations(invited_by);
CREATE INDEX IF NOT EXISTS idx_artist_preferences_group_id ON artist_preferences(group_id);
CREATE INDEX IF NOT EXISTS idx_artist_preferences_user_id ON artist_preferences(user_id);
CREATE INDEX IF NOT EXISTS idx_artist_preferences_artist_id ON artist_preferences(artist_id);
CREATE INDEX IF NOT EXISTS idx_spotify_connections_user_id ON spotify_connections(user_id);
CREATE INDEX IF NOT EXISTS idx_schedules_group_id ON schedules(group_id);
CREATE INDEX IF NOT EXISTS idx_schedules_created_by ON schedules(created_by);
CREATE INDEX IF NOT EXISTS idx_schedule_options_group_id ON schedule_options(group_id);
CREATE INDEX IF NOT EXISTS idx_schedule_options_schedule_id ON schedule_options(schedule_id);
CREATE INDEX IF NOT EXISTS idx_schedule_items_schedule_id ON schedule_items(schedule_id);
CREATE INDEX IF NOT EXISTS idx_schedule_items_performance_id ON schedule_items(performance_id);
CREATE INDEX IF NOT EXISTS idx_schedule_items_user_id ON schedule_items(user_id);
CREATE INDEX IF NOT EXISTS idx_scheduling_constraints_group_id ON scheduling_constraints(group_id);
CREATE INDEX IF NOT EXISTS idx_scheduling_constraints_user_id ON scheduling_constraints(user_id);
CREATE INDEX IF NOT EXISTS idx_meetups_group_id ON meetups(group_id);
CREATE INDEX IF NOT EXISTS idx_meetups_created_by ON meetups(created_by);
CREATE INDEX IF NOT EXISTS idx_meetup_responses_meetup_id ON meetup_responses(meetup_id);
CREATE INDEX IF NOT EXISTS idx_meetup_responses_user_id ON meetup_responses(user_id);
-- Additive migration: existing meetup/attendance data remains unchanged.
CREATE TABLE IF NOT EXISTS meetup_change_proposals (
 id TEXT PRIMARY KEY,
 meetup_id TEXT NOT NULL REFERENCES meetups(id) ON DELETE CASCADE,
 proposed_by TEXT NOT NULL REFERENCES users(id),
 original_location TEXT NOT NULL,
 original_meetup_time TEXT NOT NULL,
 proposed_location TEXT NOT NULL CHECK(length(trim(proposed_location)) > 0),
 proposed_meetup_time TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('pending','accepted','rejected','superseded')),
 created_at TEXT NOT NULL,
 resolved_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_meetup_one_pending_proposal ON meetup_change_proposals(meetup_id) WHERE status='pending';
CREATE INDEX IF NOT EXISTS idx_meetup_proposals_author ON meetup_change_proposals(proposed_by);
CREATE TABLE IF NOT EXISTS meetup_proposal_votes (
 proposal_id TEXT NOT NULL REFERENCES meetup_change_proposals(id) ON DELETE CASCADE,
 user_id TEXT NOT NULL REFERENCES users(id),
 response TEXT NOT NULL CHECK(response IN ('pending','accepted','rejected')),
 note TEXT,
 responded_at TEXT,
 PRIMARY KEY(proposal_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_meetup_proposal_votes_user ON meetup_proposal_votes(user_id);

-- Explicit imports are user-owned; merely previewing top artists does not import them.
CREATE TABLE IF NOT EXISTS spotify_imported_artists (
 user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 artist_id TEXT NOT NULL REFERENCES artists(id) ON DELETE CASCADE,
 PRIMARY KEY(user_id, artist_id)
);

CREATE TABLE IF NOT EXISTS festival_maps (
    id TEXT PRIMARY KEY,
    festival_id TEXT NOT NULL REFERENCES festivals(id) ON DELETE CASCADE,
    image_data BLOB NOT NULL,
    content_type TEXT NOT NULL,
    uploaded_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_festival_maps_festival ON festival_maps(festival_id);

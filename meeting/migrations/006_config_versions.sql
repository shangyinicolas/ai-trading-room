-- Each save of a config file or prompt from the settings page; the text before
-- the save is what a rollback restores. target is a group name or prompt:<key>.
CREATE TABLE config_versions (
    version_id INTEGER PRIMARY KEY AUTOINCREMENT,
    target TEXT NOT NULL,
    saved_at TEXT NOT NULL,
    before_text TEXT,
    after_text TEXT NOT NULL,
    changes_json TEXT NOT NULL
);
CREATE INDEX config_versions_target ON config_versions (target, version_id);

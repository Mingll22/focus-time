CREATE TABLE IF NOT EXISTS images (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, mime TEXT NOT NULL, screenshot INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS blocks (
    position INTEGER PRIMARY KEY, text TEXT, image_id TEXT REFERENCES images(id),
    CHECK ((text IS NULL) <> (image_id IS NULL))
);
CREATE TABLE IF NOT EXISTS timeline (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    image_id TEXT UNIQUE REFERENCES images(id) ON DELETE SET NULL,
    created_at REAL NOT NULL,
    note TEXT NOT NULL,
    note_revision INTEGER NOT NULL DEFAULT 0,
    read_revision INTEGER NOT NULL DEFAULT 0,
    deleting INTEGER NOT NULL DEFAULT 0 CHECK (deleting IN (0, 1)),
    CHECK (image_id IS NULL OR image_id = id)
);
CREATE INDEX IF NOT EXISTS timeline_created_at ON timeline(created_at DESC,id DESC) WHERE deleting=0;
CREATE TABLE IF NOT EXISTS image_versions (
    node_id TEXT NOT NULL REFERENCES images(id) ON DELETE CASCADE,
    version TEXT NOT NULL,
    active INTEGER NOT NULL CHECK (active IN (0, 1)),
    mime TEXT,
    PRIMARY KEY(node_id,version)
);
CREATE UNIQUE INDEX IF NOT EXISTS image_versions_active ON image_versions(node_id) WHERE active=1;
CREATE TABLE IF NOT EXISTS image_editor (
    node_id TEXT PRIMARY KEY REFERENCES images(id) ON DELETE CASCADE,
    base_version TEXT NOT NULL,
    marks TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tags (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL, color TEXT
);
CREATE TABLE IF NOT EXISTS timeline_tags (
    node_id TEXT NOT NULL REFERENCES timeline(id) ON DELETE CASCADE,
    tag_id TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY(node_id,tag_id)
);
CREATE INDEX IF NOT EXISTS timeline_tags_by_tag ON timeline_tags(tag_id,node_id);
CREATE TABLE IF NOT EXISTS mcp_access (
    id INTEGER PRIMARY KEY CHECK(id=1), token TEXT
);
INSERT OR IGNORE INTO mcp_access VALUES (1,NULL);
CREATE TABLE IF NOT EXISTS mcp_tool_settings (
    name TEXT PRIMARY KEY, enabled INTEGER NOT NULL CHECK(enabled IN (0,1))
);
CREATE TABLE IF NOT EXISTS mcp_timeline_creations (
    key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, sequence INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS desktop_settings (
    key TEXT PRIMARY KEY, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pending_image_cleanup (
    name TEXT PRIMARY KEY
);

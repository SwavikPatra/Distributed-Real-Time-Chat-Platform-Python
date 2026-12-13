-- Migration: 003_memberships.up.sql

CREATE TABLE IF NOT EXISTS memberships (
    group_id UUID REFERENCES groups(id),
    user_id UUID REFERENCES users(id),
    joined_at TIMESTAMPTZ DEFAULT now(),
    PRIMARY KEY (group_id, user_id)
);

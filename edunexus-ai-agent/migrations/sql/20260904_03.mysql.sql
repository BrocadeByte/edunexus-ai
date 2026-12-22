-- Running upgrade 20260722_02 -> 20260904_03

CREATE TABLE chat_session_memory (
    user_id BIGINT NOT NULL,
    session_id VARCHAR(64) NOT NULL,
    summary TEXT NOT NULL,
    summary_upto_sequence INTEGER NOT NULL DEFAULT '0',
    facts_json JSON NOT NULL,
    summary_staging_json JSON,
    business_state_json JSON NOT NULL,
    business_state_upto_sequence INTEGER NOT NULL DEFAULT '0',
    version INTEGER NOT NULL DEFAULT '0',
    updated_at DATETIME NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, session_id)
);

UPDATE alembic_version SET version_num='20260904_03' WHERE alembic_version.version_num = '20260722_02';

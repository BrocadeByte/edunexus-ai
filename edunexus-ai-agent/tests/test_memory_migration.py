import os
from pathlib import Path
import sqlite3
import subprocess
import sys


# 验证记忆迁移可升级、降级后再升级，保留原消息并生成正确的离线 MySQL 建表语句。
def test_migration_roundtrip_and_offline_mysql_sql(tmp_path):
    root = Path(__file__).resolve().parents[1]
    path = tmp_path / "migration.sqlite"
    env = dict(os.environ, DATABASE_URL="sqlite+aiosqlite:///" + path.as_posix())

    # 使用指定环境运行 Alembic 子进程，断言成功并返回输出以供迁移检查。
    def alembic(*args, environment=env):
        result = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=root,
                                env=environment, capture_output=True, text=True, encoding="utf-8")
        assert result.returncode == 0, result.stderr
        return result.stdout

    alembic("upgrade", "head")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "20261220_04"
        columns = {row[1] for row in db.execute("PRAGMA table_info(chat_session_memory)")}
        assert {"summary_upto_sequence", "facts_json", "business_state_json", "version"} <= columns
        db.execute("INSERT INTO chat_message (id,session_id,request_id,role,content,sequence) "
                   "VALUES (1,'s','r','user','original',1)")
    alembic("downgrade", "20260722_02")
    alembic("upgrade", "head")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT content, memory_pending FROM chat_message").fetchone() == ("original", 0)
        assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "20261220_04"
    mysql_env = dict(env, DATABASE_URL="mysql+asyncmy://unused:unused@127.0.0.1/unused")
    sql = alembic("upgrade", "20260722_02:20261220_04", "--sql", environment=mysql_env)
    assert "CREATE TABLE user_memory" in sql
    assert "memory_pending" in sql
    assert "CREATE TABLE chat_session_memory" in sql
    assert "PRIMARY KEY (user_id, session_id)" in sql
    assert "facts_json JSON" in sql
    assert "DELETE FROM chat_message" not in sql and "DROP TABLE chat_message" not in sql

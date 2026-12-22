"""${message}"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
${imports if imports else ""}
revision: str = ${repr(up_revision)}
down_revision: Union[str, None] = ${repr(down_revision)}
branch_labels: Union[str, Sequence[str], None] = ${repr(branch_labels)}
depends_on: Union[str, Sequence[str], None] = ${repr(depends_on)}

# 执行本次迁移的升级操作；未生成变更时保留空实现。
def upgrade() -> None:
    ${upgrades if upgrades else "pass"}

# 执行本次迁移的回退操作；未生成变更时保留空实现。
def downgrade() -> None:
    ${downgrades if downgrades else "pass"}

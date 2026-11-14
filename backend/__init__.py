"""启途鉴约 - backend 包入口。

加载 .env 文件中的真实 API 凭据到环境变量。
"""
import os
from pathlib import Path

# 加载 .env 文件（避免引入 python-dotenv 依赖，手写最小实现）
_PROJECT_ROOT = Path(__file__).parent.parent
_env_file = _PROJECT_ROOT / ".env"
if _env_file.exists():
    with open(_env_file, encoding="utf-8") as _f:
        for _line in _f:
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _v = _line.split("=", 1)
            # setdefault：不覆盖系统已有的环境变量
            os.environ.setdefault(_k.strip(), _v.strip())

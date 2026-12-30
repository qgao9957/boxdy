#!/usr/bin/env python3
"""SubGate 启动脚本。

    python run.py serve          # 面板 3316 + 订阅 3317
    python run.py refresh        # 只拉取订阅、生成 wbdy 文件
    python run.py add <订阅链接>  # 添加订阅源
    python run.py nodes          # 看看合并后的节点池
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from subgate.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())

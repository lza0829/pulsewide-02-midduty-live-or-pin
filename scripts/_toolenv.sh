#!/bin/sh
# 观测栈脚本共用的工具路径引导：
#  - 标准 Docker 镜像里 iverilog/yosys 已在 /usr/bin，直接用；
#  - 本开发容器以普通用户运行、无 root，工具解包在 ~/.local/prefix，
#    包装脚本在 ~/.local/bin（见环境搭建记录），这里补上 PATH。
# 仅在找不到 iverilog 时才追加，避免污染标准环境。
if ! command -v iverilog >/dev/null 2>&1; then
    for d in "$HOME/.local/bin" /home/node/.local/bin; do
        if [ -x "$d/iverilog" ]; then
            PATH="$d:$PATH"
            export PATH
            break
        fi
    done
fi
# 让 Python 能找到仓库内 harness 包（后端以 PYTHONPATH 启动时无需此句）
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

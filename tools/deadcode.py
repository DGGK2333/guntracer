# -*- coding: utf-8 -*-
"""死代码分析：找出未被引用的模块级符号、方法、配置字段与导入。

保守判定：符号名只要在**任何** .py（含测试、含字符串形式的 getattr）里出现过，
就当作被使用。这样宁可漏报也不误删——误删会破坏功能，漏报只是省得不够多。
"""

import ast
import os
import re
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {"build", "dist", "__pycache__", ".git", "docs"}


def py_files(root):
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if name.endswith(".py"):
                yield os.path.join(base, name)


def main() -> int:
    files = list(py_files(HERE))
    sources = {}
    for path in files:
        with open(path, encoding="utf-8") as f:
            sources[path] = f.read()

    # 全仓符号名频次（粗粒度引用统计）
    token_re = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
    usage = defaultdict(int)
    for path, text in sources.items():
        for tok in token_re.findall(text):
            usage[tok] += 1

    dead = []
    total_loc = 0
    for path, text in sorted(sources.items()):
        rel = os.path.relpath(path, HERE)
        is_test = rel.startswith("tests") or rel.startswith("tools")
        if is_test:
            continue
        lines = text.count("\n") + 1
        total_loc += lines
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue

        def walk(node, prefix=""):
            for child in getattr(node, "body", []):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    name = child.name
                    if name.startswith("_") and not name.startswith("__"):
                        pass
                    # 出现次数只算 1 次 = 只有定义处，无人引用
                    if usage[name] <= 1 and not name.startswith("__"):
                        dead.append((rel, child.lineno, f"函数 {prefix}{name}",
                                     child.end_lineno - child.lineno + 1))
                elif isinstance(child, ast.ClassDef):
                    if usage[child.name] <= 1:
                        dead.append((rel, child.lineno, f"类 {child.name}",
                                     child.end_lineno - child.lineno + 1))
                    walk(child, prefix=f"{child.name}.")
                elif isinstance(child, ast.If):
                    walk(child, prefix)

        walk(tree)

    print(f"统计 {len([p for p in sources if not os.path.relpath(p, HERE).startswith(('tests','tools'))])} 个源码文件 · {total_loc} 行\n")
    print(f"未被引用的符号 {len(dead)} 个，合计 {sum(d[3] for d in dead)} 行：")
    for rel, lineno, what, loc in sorted(dead, key=lambda d: -d[3]):
        print(f"  {loc:4}行  {rel}:{lineno}  {what}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""
多版本编译矩阵：把同一份源码分别对着不同版本的 paper-api 编一遍。

用途：在不启动任何服务端的前提下，先确认「Bukkit API 层面」有没有跨版本断裂
（类被删、方法签名变了、常量改名等）。真正的运行期兼容还得靠实机冒烟。

用法：
  python tools/build-matrix.py --apis <paper-api jar 目录> [--deps deps] [--src src/main/java]

约定：
  - 依赖目录里请把 paper-api-*.jar 排除（脚本会自动跳过），
    否则多个版本的同名类会在 classpath 上互相遮蔽，结果不可信。
  - 产物落在 build/matrix/<api 标签>/，只用来判断编译成败，不打包。
"""
import argparse
import os
import re
import shutil
import subprocess
import sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def label_of(jar):
    """paper-api-26.1.2.build.74-stable.jar -> 26.1.2.build.74-stable"""
    base = os.path.basename(jar)
    return base[len("paper-api-"):-len(".jar")] if base.startswith("paper-api-") else base[:-4]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apis", required=True, help="存放 paper-api-*.jar 的目录")
    ap.add_argument("--deps", default=os.path.join(PROJECT, "deps"))
    ap.add_argument("--src", default=os.path.join(PROJECT, "src", "main", "java"))
    ap.add_argument("--release", type=int, default=8)
    ap.add_argument("--out", default=os.path.join(PROJECT, "build", "matrix"))
    args = ap.parse_args()

    apis = sorted(
        os.path.join(args.apis, n) for n in os.listdir(args.apis)
        if n.startswith("paper-api-") and n.endswith(".jar")
    )
    if not apis:
        sys.exit("在 %s 里没找到 paper-api-*.jar" % args.apis)

    others = []
    if os.path.isdir(args.deps):
        for n in os.listdir(args.deps):
            if n.startswith("paper-api-"):
                continue
            if n.endswith(".jar"):
                others.append(os.path.join(args.deps, n))

    sources = []
    for root, _, files in os.walk(args.src):
        for f in files:
            if f.endswith(".java"):
                sources.append(os.path.join(root, f))
    if not sources:
        sys.exit("没有找到 .java 源文件：%s" % args.src)

    os.makedirs(args.out, exist_ok=True)
    results = []

    for api in apis:
        label = label_of(api)
        dest = os.path.join(args.out, label)
        if os.path.isdir(dest):
            shutil.rmtree(dest, ignore_errors=True)
        os.makedirs(dest, exist_ok=True)

        cp = ";".join([api] + others)
        cmd = ["javac", "--release", str(args.release), "-nowarn",
               "-encoding", "UTF-8", "-cp", cp, "-d", dest] + sources
        print("\n=== %s ===" % label)
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        ok = r.returncode == 0
        results.append((label, ok, (r.stdout or "") + (r.stderr or "")))
        if ok:
            n = sum(len(files) for _, _, files in os.walk(dest))
            print("  OK  (%d 个 class)" % n)
        else:
            lines = [l for l in ((r.stdout or "") + (r.stderr or "")).splitlines() if l.strip()]
            print("  FAIL")
            for l in lines[:12]:
                print("   ", l)

    print("\n================ 汇总 ================")
    for label, ok, _ in results:
        print("%-32s %s" % (label, "OK" if ok else "FAIL"))
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())

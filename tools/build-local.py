# -*- coding: utf-8 -*-
"""
不依赖 Gradle 的本地构建：javac + jar，产物与 build.gradle 完全等价。

为什么要这个脚本：本机没有 Gradle 缓存（~/.gradle 不存在），wrapper 还要先下 100MB+
发行包；而这台机器上 javac（Zulu 25）是现成的。build.gradle 的职责只有三件事
——拼编译依赖、按 Java 8 编译、给 plugin.yml 注入占位符并打包 —— 照做就行。

步骤（与 build.gradle 一一对应）：
  1) 依赖：读 deps/ 目录里的 jar（由 tools/fetch-deps.py 拉取，含传递依赖）
  2) 编译：javac --release 8（等价 options.release = 8）
  3) 资源：复制 src/main/resources，并对 plugin.yml 做 ${...} 注入（等价 processResources）
  4) 打包：jar + Manifest + LICENSE（等价 jar 任务）
  5) 校验：逐个 class 检查 major version == 52（等价 verifyBytecode）

用法：
  python tools/fetch-deps.py deps          # 第一次先拉依赖
  python tools/build-local.py              # 构建，产物落在 build/libs/
"""
import os
import re
import shutil
import subprocess
import sys
import zipfile

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEPS = os.path.join(PROJECT, "deps")
SRC = os.path.join(PROJECT, "src", "main", "java")
RES = os.path.join(PROJECT, "src", "main", "resources")
OUT = os.path.join(PROJECT, "build", "local")
CLASSES = os.path.join(OUT, "classes")
RESOUT = os.path.join(OUT, "resources")
LIBS = os.path.join(PROJECT, "build", "libs")


def read_properties(path):
    props = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            props[k.strip()] = v.strip()
    return props


def classpath():
    if not os.path.isdir(DEPS):
        sys.exit("缺少依赖目录 %s，先跑：python tools/fetch-deps.py deps" % DEPS)
    jars = []
    for name in sorted(os.listdir(DEPS)):
        if not name.endswith(".jar"):
            continue
        # guava 21 是 bungeecord-chat 带出来的老版本，和 paper-api 要的 33.x 冲突，
        # 让 33.x 优先（服务端实际自带的也是 33.x）。
        if name.startswith("guava-") and not name.startswith("guava-33"):
            continue
        jars.append(os.path.join(DEPS, name))
    if not any("paper-api" in os.path.basename(j) for j in jars):
        sys.exit("依赖里没有 paper-api，先跑：python tools/fetch-deps.py deps")
    return os.pathsep.join(jars)


def compile_sources(cp):
    sources = []
    for root, _dirs, files in os.walk(SRC):
        for fn in files:
            if fn.endswith(".java"):
                sources.append(os.path.join(root, fn))
    argfile = os.path.join(OUT, "sources.txt")
    with open(argfile, "w", encoding="utf-8") as f:
        for s in sources:
            f.write('"%s"\n' % s.replace("\\", "\\\\"))
    cmd = [
        "javac", "-encoding", "UTF-8", "--release", "8",
        "-Xlint:-options", "-nowarn",
        "-cp", cp, "-d", CLASSES, "@" + argfile,
    ]
    print("javac: %d 个源文件" % len(sources))
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.stdout.strip():
        print(r.stdout.strip())
    if r.returncode != 0:
        print(r.stderr.strip())
        sys.exit("编译失败")


def process_resources(props):
    if os.path.isdir(RESOUT):
        shutil.rmtree(RESOUT)
    shutil.copytree(RES, RESOUT)
    tokens = {
        "version": props["plugin_version"],
        "apiVersion": props["bukkit_api_version"],
        "pluginName": props["plugin_name"],
        "mainClass": props["plugin_main"],
    }

    def expand(text):
        for k, v in tokens.items():
            text = text.replace("${%s}" % k, v)
        return text

    yml = os.path.join(RESOUT, "plugin.yml")
    with open(yml, "r", encoding="utf-8") as f:
        content = f.read()
    with open(yml, "w", encoding="utf-8", newline="\n") as f:
        f.write(expand(content))


def build_jar(props):
    os.makedirs(LIBS, exist_ok=True)
    jar_path = os.path.join(
        LIBS, "%s-%s.jar" % (props["archives_base_name"], props["plugin_version"])
    )
    manifest = os.path.join(OUT, "MANIFEST.MF")
    # newline="" 很关键：MANIFEST 的换行必须严格是 CRLF，
    # 若再让 Python 做一次换行转换就会变成 CRCRLF，服务端读 manifest 时报
    # "invalid manifest format"。
    with open(manifest, "w", encoding="utf-8", newline="") as f:
        f.write("Manifest-Version: 1.0\r\n")
        f.write("Implementation-Title: %s\r\n" % props["plugin_name"])
        f.write("Implementation-Version: %s\r\n" % props["plugin_version"])
        f.write("Specification-Title: Bukkit-Plugin\r\n")
        f.write("Built-With-Paper-API: %s\r\n" % props["paper_api_version"])
        f.write("Bytecode-Target: Java 8\r\n")
        f.write("\r\n")

    if os.path.exists(jar_path):
        os.remove(jar_path)
    with zipfile.ZipFile(jar_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("META-INF/MANIFEST.MF", open(manifest, "rb").read())
        for root, _dirs, files in os.walk(CLASSES):
            for fn in files:
                if not fn.endswith(".class"):
                    continue
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, CLASSES).replace("\\", "/")
                zf.write(full, rel)
        for root, _dirs, files in os.walk(RESOUT):
            for fn in files:
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, RESOUT).replace("\\", "/")
                zf.write(full, rel)
        lic = os.path.join(PROJECT, "LICENSE")
        if os.path.exists(lic):
            zf.write(lic, "LICENSE_%s" % props["archives_base_name"])
    return jar_path


def verify(jar_path, expected_major=52):
    checked = 0
    bad = []
    with zipfile.ZipFile(jar_path) as zf:
        for entry in zf.namelist():
            if not entry.endswith(".class"):
                continue
            head = zf.read(entry)[:8]
            major = ((head[6] & 0xFF) << 8) | (head[7] & 0xFF)
            checked += 1
            if major != expected_major:
                bad.append("%s (major=%d)" % (entry, major))
    if bad:
        sys.exit("字节码版本校验失败，期望 major=%d：\n  %s" % (expected_major, "\n  ".join(bad)))
    print("字节码校验通过：%d 个 class 全部为 Java 8 (major=52)" % checked)


def main():
    props = read_properties(os.path.join(PROJECT, "gradle.properties"))
    if os.path.isdir(CLASSES):
        shutil.rmtree(CLASSES)
    os.makedirs(CLASSES, exist_ok=True)
    cp = classpath()
    compile_sources(cp)
    process_resources(props)
    jar_path = build_jar(props)
    verify(jar_path)
    print("")
    print("插件产物: %s" % jar_path)
    print("文件大小: %.1f KiB" % (os.path.getsize(jar_path) / 1024.0))


if __name__ == "__main__":
    main()

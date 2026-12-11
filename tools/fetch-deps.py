# -*- coding: utf-8 -*-
"""
把 paper-api / netty / gson 的 Maven 依赖（含传递依赖）拉到本地目录，供 javac 使用。

为什么需要它：这台机器上没有 Gradle 缓存（~/.gradle 不存在），而 build.gradle 的
compileOnly 依赖是传递的（paper-api 会带出 guava、adventure、brigadier、annotations…），
手工一个个下 jar 会漏。这里按 POM 递归解析，只取 compile/runtime 作用域。

用法：python tools/fetch-deps.py [输出目录]
"""
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

PROXY = os.environ.get("MLC_PROXY", "http://192.168.10.110:65533")
REPOS = [
    "https://repo.papermc.io/repository/maven-public/",
    "https://repo1.maven.org/maven2/",
]

ROOTS = [
    "io.papermc.paper:paper-api:26.3.build.271-stable",
    "io.netty:netty-transport:4.1.115.Final",
    "io.netty:netty-common:4.1.115.Final",
    "com.google.code.gson:gson:2.13.2",
]

NS = "{http://maven.apache.org/POM/4.0.0}"
_opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({"http": PROXY, "https": PROXY})
)


def fetch(url):
    return _opener.open(url, timeout=60).read()


def try_fetch(rel):
    for base in REPOS:
        try:
            return fetch(base + rel)
        except Exception:
            continue
    return None


def parse_pom(data):
    root = ET.fromstring(data)
    props = {}
    for p in root.findall(NS + "properties/*"):
        props[p.tag.replace(NS, "")] = (p.text or "").strip()

    def ver(text):
        if not text:
            return text
        m = re.fullmatch(r"\$\{([^}]+)\}", text.strip())
        if m:
            return props.get(m.group(1), text)
        return text.strip()

    parent = root.find(NS + "parent")
    parent_g = parent.findtext(NS + "groupId") if parent is not None else None
    parent_v = parent.findtext(NS + "version") if parent is not None else None

    # dependencyManagement 里的版本表（含 import 进来的 BOM）。
    # paper-api 的 adventure 依赖版本全来自 adventure-bom，不解析这张表就会
    # 出现 “找不到 net.kyori.adventure.audience.Audience” 这类连锁缺失。
    managed = {}
    for d in root.findall(NS + "dependencyManagement/" + NS + "dependencies/" + NS + "dependency"):
        g = (d.findtext(NS + "groupId") or "").strip()
        a = (d.findtext(NS + "artifactId") or "").strip()
        v = ver(d.findtext(NS + "version"))
        typ = (d.findtext(NS + "type") or "jar").strip()
        scope = (d.findtext(NS + "scope") or "").strip()
        if typ == "pom" and scope == "import" and g and a and v:
            bom = load_bom(g, a, v)
            managed.update(bom)
            continue
        if g and a and v:
            managed[g + ":" + a] = v

    deps = []
    for d in root.findall(NS + "dependencies/" + NS + "dependency"):
        scope = (d.findtext(NS + "scope") or "compile").strip()
        optional = (d.findtext(NS + "optional") or "false").strip()
        if optional == "true" or scope in ("test", "provided", "system"):
            continue
        g = (d.findtext(NS + "groupId") or "").strip()
        a = (d.findtext(NS + "artifactId") or "").strip()
        v = ver(d.findtext(NS + "version"))
        if v is None or v.startswith("${"):
            v = managed.get(g + ":" + a)
        if not v and parent_v and g == parent_g:
            v = parent_v
        if not g or not a or not v or v.startswith("${"):
            continue
        deps.append("%s:%s:%s" % (g, a, v))
    return deps


_BOM_CACHE = {}


def load_bom(g, a, v):
    key = "%s:%s:%s" % (g, a, v)
    if key in _BOM_CACHE:
        return _BOM_CACHE[key]
    result = {}
    path = "%s/%s/%s/%s-%s.pom" % (g.replace(".", "/"), a, v, a, v)
    data = try_fetch(path)
    if data is not None:
        try:
            root = ET.fromstring(data)
            for d in root.findall(NS + "dependencyManagement/" + NS + "dependencies/" + NS + "dependency"):
                dg = (d.findtext(NS + "groupId") or "").strip()
                da = (d.findtext(NS + "artifactId") or "").strip()
                dv = (d.findtext(NS + "version") or "").strip()
                if dg and da and dv and not dv.startswith("${"):
                    result[dg + ":" + da] = dv
        except Exception:
            pass
    _BOM_CACHE[key] = result
    return result


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "deps")
    out = os.path.abspath(out)
    os.makedirs(out, exist_ok=True)

    seen = set()
    queue = list(ROOTS)
    missing = []
    while queue:
        coord = queue.pop()
        if coord in seen:
            continue
        seen.add(coord)
        g, a, v = coord.split(":")
        path = "%s/%s/%s/%s-%s" % (g.replace(".", "/"), a, v, a, v)
        pom = try_fetch(path + ".pom")
        if pom is None:
            missing.append(coord + " (pom)")
            continue
        jar_name = "%s-%s.jar" % (a, v)
        target = os.path.join(out, jar_name)
        if not os.path.exists(target) or os.path.getsize(target) == 0:
            jar = try_fetch(path + ".jar")
            if jar is None:
                missing.append(coord + " (jar)")
            else:
                with open(target, "wb") as f:
                    f.write(jar)
                print("downloaded", jar_name, len(jar))
        for d in parse_pom(pom):
            if d not in seen:
                queue.append(d)

    print("total jars:", len([n for n in os.listdir(out) if n.endswith('.jar')]))
    if missing:
        print("MISSING:")
        for m in missing:
            print("  ", m)


if __name__ == "__main__":
    main()

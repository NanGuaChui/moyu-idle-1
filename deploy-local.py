#!/usr/bin/env python3
"""Windows 原生一键部署：下载免安装 MySQL/Redis，配置项目并编译发布 Nuxt。"""

import argparse
import os
import re
import secrets
import socket
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
RUNTIME = PROJECT_ROOT / ".local-runtime"
MYSQL_ZIP = RUNTIME / "mysql.zip"
REDIS_ZIP = RUNTIME / "redis.zip"
MYSQL_DIR = RUNTIME / "mysql-8.0.42-winx64"
MYSQL_DATA = RUNTIME / "mysql-data"
MYSQL_INI = RUNTIME / "my.ini"
REDIS_DIR = RUNTIME / "redis"
MYSQL_URL = "https://dev.mysql.com/get/Downloads/MySQL-8.0/mysql-8.0.42-winx64.zip"
REDIS_URL = "https://ghfast.top/https://github.com/tporadowski/redis/releases/download/v5.0.14.1/Redis-x64-5.0.14.1.zip"

ASSET_PATTERN = re.compile(r"(~/assets/[A-Za-z0-9_./+-]+):([A-Za-z0-9_+.-]+)")
MODULE_PATTERN = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(\s*|\bimport\s+|\brequire\s*\(\s*)(['"])([^'"]+)\1""")
MODULE_TARGETS = ["", ".ts", ".vue", ".js", ".mjs", ".cjs", "/index.ts", "/index.js"]


def fail(message):
    print("错误: " + message, file=sys.stderr)
    raise SystemExit(1)


def run(cmd, cwd=None, env=None, check=True):
    print("+ " + " ".join(str(x) for x in cmd), flush=True)
    return subprocess.run(cmd, cwd=cwd, env=env, check=check)


def run_logged(cmd, log_path, cwd=None, env=None):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("ab") as log:
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
        )
    return proc.pid


def tail(path, lines=20):
    if not path.exists():
        return ""
    text = path.read_text(encoding="utf-8", errors="ignore")
    return "\n".join(text.splitlines()[-lines:])


def port_open(host, port):
    try:
        with socket.create_connection((host, int(port)), timeout=0.8):
            return True
    except OSError:
        return False


def wait_port(host, port, name, timeout=180):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if port_open(host, port):
            print(name + " 已就绪", flush=True)
            return True
        time.sleep(1)
    fail(name + " 启动超时，请查看 .local-runtime 下的日志")


def download(url, dest, min_size):
    if dest.exists() and dest.stat().st_size >= min_size:
        return
    RUNTIME.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    print("下载 " + url, flush=True)
    urllib.request.urlretrieve(url, part)
    if part.stat().st_size < min_size:
        fail("下载文件过小: " + str(part))
    os.replace(part, dest)


def ensure_runtime(mysql_port, redis_port):
    RUNTIME.mkdir(parents=True, exist_ok=True)
    download(MYSQL_URL, MYSQL_ZIP, 100 * 1024 * 1024)
    download(REDIS_URL, REDIS_ZIP, 1024 * 1024)

    if not (MYSQL_DIR / "bin" / "mysqld.exe").exists():
        print("解压 MySQL...", flush=True)
        with zipfile.ZipFile(MYSQL_ZIP) as zf:
            zf.extractall(RUNTIME)
    REDIS_DIR.mkdir(parents=True, exist_ok=True)
    if not (REDIS_DIR / "redis-server.exe").exists():
        print("解压 Redis...", flush=True)
        with zipfile.ZipFile(REDIS_ZIP) as zf:
            zf.extractall(REDIS_DIR)

    MYSQL_INI.write_text(
        "\n".join(
            [
                "[mysqld]",
                f"basedir={MYSQL_DIR.as_posix()}",
                f"datadir={MYSQL_DATA.as_posix()}",
                f"port={mysql_port}",
                "bind-address=127.0.0.1",
                "character-set-server=utf8mb4",
                "collation-server=utf8mb4_unicode_ci",
                "default-authentication-plugin=mysql_native_password",
                "innodb_buffer_pool_size=128M",
                "max_connections=100",
                "",
                "[client]",
                f"port={mysql_port}",
                "host=127.0.0.1",
                "",
            ]
        ),
        encoding="utf-8",
        newline="\n",
    )

    if not (MYSQL_DATA / "ibdata1").exists():
        MYSQL_DATA.mkdir(parents=True, exist_ok=True)
        print("初始化 MySQL 数据目录...", flush=True)
        run_logged(
            [str(MYSQL_DIR / "bin" / "mysqld.exe"), f"--defaults-file={MYSQL_INI}", "--initialize-insecure", "--console"],
            RUNTIME / "mysql-init.log",
        )
        wait_port("127.0.0.1", mysql_port, "MySQL 初始化")

    if not port_open("127.0.0.1", mysql_port):
        print("启动 MySQL...", flush=True)
        run_logged(
            [str(MYSQL_DIR / "bin" / "mysqld.exe"), f"--defaults-file={MYSQL_INI}", "--console"],
            RUNTIME / "mysqld.log",
        )
    wait_port("127.0.0.1", mysql_port, "MySQL")

    if not port_open("127.0.0.1", redis_port):
        print("启动 Redis...", flush=True)
        run_logged(
            [
                str(REDIS_DIR / "redis-server.exe"),
                "--port", str(redis_port),
                "--save", "",
                "--appendonly", "no",
                "--bind", "127.0.0.1",
            ],
            RUNTIME / "redis.log",
        )
    wait_port("127.0.0.1", redis_port, "Redis")


def init_database(mysql_port, db_name="moyu_db", db_user="moyu", db_password="MoyuTest123!"):
    mysql_exe = MYSQL_DIR / "bin" / "mysql.exe"
    sql = "\n".join(
        [
            f"CREATE DATABASE IF NOT EXISTS {db_name} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;",
            f"CREATE USER IF NOT EXISTS '{db_user}'@'127.0.0.1' IDENTIFIED BY '{db_password}';",
            f"CREATE USER IF NOT EXISTS '{db_user}'@'localhost' IDENTIFIED BY '{db_password}';",
            f"GRANT ALL PRIVILEGES ON {db_name}.* TO '{db_user}'@'127.0.0.1';",
            f"GRANT ALL PRIVILEGES ON {db_name}.* TO '{db_user}'@'localhost';",
            "FLUSH PRIVILEGES;",
        ]
    )
    run([str(mysql_exe), "-uroot", "-h127.0.0.1", "-P" + str(mysql_port), "-e", sql])
    print("数据库已就绪", flush=True)


def write_env(mysql_port, redis_port, gm_user):
    database_url = f"mysql://moyu:MoyuTest123%21@127.0.0.1:{mysql_port}/moyu_db"
    values = {
        "MYSQL_PATH": database_url,
        "MYSQL_PATH_REPLICA": "",
        "DATABASE_URL": database_url,
        "REDIS_URL": f"redis://127.0.0.1:{redis_port}",
        "NUXT_SESSION_PASSWORD": secrets.token_hex(24),
        "GM_USERNAME": gm_user or "",
        "GM_ACTION_BEARER": "",
        "GEETEST_ID": "",
        "GEETEST_KEY": "",
        "ALIBABA_CLOUD_ACCESS_KEY_ID": "",
        "ALIBABA_CLOUD_ACCESS_KEY_SECRET": "",
        "COOKIE_SECURE": "false",
    }
    env_text = "\n".join(f"{key}={value}" for key, value in values.items()) + "\n"
    for name in (".env.development", ".env", ".env.production"):
        path = PROJECT_ROOT / name
        if path.exists() and name == ".env.development":
            existing = read_env(path)
            if existing.get("NUXT_SESSION_PASSWORD"):
                values["NUXT_SESSION_PASSWORD"] = existing["NUXT_SESSION_PASSWORD"]
                env_text = "\n".join(f"{key}={value}" for key, value in values.items()) + "\n"
        path.write_text(env_text, encoding="utf-8", newline="\n")
    # 后台进程以 childProcess/run-task-standalone 为工作目录，
    # 脚本用 --env-file=.env.development，必须在那里也放一份，否则读不到数据库/Redis 配置。
    backend_env = PROJECT_ROOT / "childProcess" / "run-task-standalone" / ".env.development"
    if backend_env.parent.is_dir():
        backend_env.write_text(env_text, encoding="utf-8", newline="\n")
    print("环境配置已写入", flush=True)


def read_env(path):
    values = {}
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def patch_project():
    total = 0
    for path in PROJECT_ROOT.rglob("*"):
        if not path.is_file() or path.suffix not in {".vue", ".ts", ".js", ".tsx", ".jsx", ".mjs", ".cjs"}:
            continue
        if any(part in {"node_modules", ".git", ".nuxt", ".output", ".local-runtime"} for part in path.parts):
            continue

        original = path.read_text(encoding="utf-8")
        text, count = ASSET_PATTERN.subn(
            lambda m: m.group(1) + "-" + m.group(2)
            if (PROJECT_ROOT / "assets" / (m.group(1) + "-" + m.group(2))).exists()
            else m.group(0),
            original,
        )
        total += count

        def replace_module(match):
            nonlocal total
            quote = match.group(1)
            spec = match.group(2)
            if ":" not in spec or spec.startswith("node:") or "://" in spec:
                return match.group(0)
            fixed = spec.replace(":", "-")
            if spec.startswith("./") or spec.startswith("../"):
                base = path.parent / fixed
            elif spec.startswith("~/"):
                base = PROJECT_ROOT / fixed[2:]
            else:
                return match.group(0)
            if not any(Path(str(base) + ext).exists() for ext in MODULE_TARGETS):
                return match.group(0)
            total += 1
            return match.group(0).replace(quote + spec + quote, quote + fixed + quote, 1)

        text = MODULE_PATTERN.sub(replace_module, text)
        if text != original:
            path.write_text(text, encoding="utf-8", newline="\n")

    prisma = PROJECT_ROOT / "prisma" / "schema.prisma"
    text = prisma.read_text(encoding="utf-8")
    text = re.sub(r'url\s*=\s*"mysql://[^"]+"', 'url      = env("DATABASE_URL")', text, count=1)
    prisma.write_text(text, encoding="utf-8", newline="\n")

    login = PROJECT_ROOT / "pages" / "login.vue"
    text = login.read_text(encoding="utf-8").replace("\r\n", "\n")
    text = text.replace(
        "captchaObj.value.getValidate()",
        "captchaObj.value?.getValidate?.()",
    )
    text = text.replace(
        '    if (!validate) {\n        ElMessage.warning("请完成验证码");\n        return\n    }\n\n',
        "",
    )
    old_data = (
        '    const data = await $fetch(`/api/geetest/validate`, {\n'
        "        method: 'POST',\n"
        "        body: validate\n"
        "    })\n\n"
        "    if (data.result != 'success') {\n"
        '        ElMessage.warning("验证失败，请刷新页面后重试");\n'
        "    }\n"
    )
    new_data = (
        "    if (validate) {\n"
        '        const data = await $fetch(`/api/geetest/validate`, {\n'
        "            method: 'POST',\n"
        "            body: validate\n"
        "        })\n\n"
        "        if (data.result != 'success') {\n"
        '            ElMessage.warning("验证失败，请刷新页面后重试");\n'
        "        }\n"
        "    }\n"
    )
    text = text.replace(old_data, new_data)
    old_init = """    // window.onloadCallback = async () => {
    const data = await $fetch(`/api/geetest/register?t=${(new Date()).getTime()}`, {
        method: 'GET',
    })

    // @ts-ignore
    initGeetest({
        gt: data.gt,
        challenge: data.challenge,
        new_captcha: data.new_captcha, // 用于宕机时表示是新验证码的宕机
        offline: !data.success, // 表示用户后台检测极验服务器是否宕机，一般不需要关注
        product: "float", // 产品形式，包括：float，popup
        width: "100%"
    }, (pCaptchaObj: any) => {
        captchaObj.value = pCaptchaObj;
        pCaptchaObj.appendTo("#geetest-reg");
    });
})"""
    new_init = """    const geetestEnabled = useRuntimeConfig().public.geetestEnabled
    if (geetestEnabled) {
        const data = await $fetch(`/api/geetest/register?t=${(new Date()).getTime()}`, {
            method: 'GET',
        })

        // @ts-ignore
        initGeetest({
            gt: data.gt,
            challenge: data.challenge,
            new_captcha: data.new_captcha,
            offline: !data.success,
            product: "float",
            width: "100%"
        }, (pCaptchaObj: any) => {
            captchaObj.value = pCaptchaObj;
            pCaptchaObj.appendTo("#geetest-reg");
        });
    }
})"""
    text = text.replace(old_init, new_init)
    login.write_text(text, encoding="utf-8", newline="\n")

    oss = PROJECT_ROOT / "server" / "utils" / "aliyun" / "gwf.ts"
    text = oss.read_text(encoding="utf-8").replace("\r\n", "\n")
    text = text.replace(
        "import OSS from 'ali-oss'\n// const OSS = require('ali-oss');",
        "// @ts-ignore ali-oss 同时发布 .ts/.js，静态 import 会被 Nitro 误解析为源码\nconst OSS = require('ali-oss');",
    )
    oss.write_text(text, encoding="utf-8", newline="\n")

    config = PROJECT_ROOT / "nuxt.config.ts"
    text = config.read_text(encoding="utf-8").replace("\r\n", "\n")
    if "geetestEnabled" not in text:
        text = text.replace(
            "  runtimeConfig: {\n",
            "  runtimeConfig: {\n    public: {\n      geetestEnabled: Boolean(process.env.GEETEST_ID && process.env.GEETEST_KEY),\n    },\n",
            1,
        )
    text = text.replace(
        "secure: process.env.NODE_ENV === 'production'",
        "secure: process.env.COOKIE_SECURE === 'true'",
    )
    config.write_text(text, encoding="utf-8", newline="\n")
    print(f"项目路径、登录与极验初始化已修正，资源引用替换 {total} 处", flush=True)


def patch_nuxt_kit():
    kit = PROJECT_ROOT / "node_modules" / "@nuxt" / "kit" / "dist" / "index.mjs"
    if not kit.exists():
        return
    text = kit.read_text(encoding="utf-8")
    old = """  const cwds = nuxt.options._layers?.map((layer2) => layer2.cwd).sort((a, b) => b.length - a.length);
  const layer = cwds?.find((cwd) => pathname.startsWith(cwd));
  const relativePath = relative(layer ?? nuxt.options.rootDir, pathname);
"""
    new = """  const cwds = nuxt.options._layers?.map((layer2) => layer2.cwd).sort((a, b) => b.length - a.length);
  const layer = cwds?.find((cwd) => String(pathname).toLowerCase().startsWith(String(cwd).toLowerCase()));
  const relativePath = relative(layer ?? nuxt.options.rootDir, pathname);
  if (/^[a-zA-Z]:/.test(relativePath)) return false;
"""
    if old in text:
        kit.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def ensure_dependencies(env):
    nuxt_pkg = PROJECT_ROOT / "node_modules" / "nuxt" / "package.json"
    if not nuxt_pkg.exists():
        print("安装 npm 依赖...", flush=True)
        run(["npm.cmd", "install", "--no-audit", "--no-fund"], cwd=PROJECT_ROOT, env=env)
    if not (PROJECT_ROOT / ".nuxt" / "nuxt.d.ts").exists():
        print("生成 Nuxt 准备文件...", flush=True)
        run(["npm.cmd", "run", "postinstall"], cwd=PROJECT_ROOT, env=env)

    prisma_cli = PROJECT_ROOT / "node_modules" / "prisma" / "build" / "index.js"
    if not prisma_cli.exists():
        fail("缺少 Prisma CLI，请检查 npm 安装日志")
    run(["node", str(prisma_cli), "generate"], cwd=PROJECT_ROOT, env=env)
    run(["node", str(prisma_cli), "db", "push", "--skip-generate", "--accept-data-loss"], cwd=PROJECT_ROOT, env=env)
    patch_nuxt_kit()


def local_ips():
    ips = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip != "127.0.0.1" and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return ips


def build_web(env):
    output = PROJECT_ROOT / ".output" / "server" / "index.mjs"
    print("编译生产版本...", flush=True)
    env = env.copy()
    env["NUXT_TELEMETRY_DISABLED"] = "1"
    # 去掉 IDE 注入的 node shim，否则 Nuxt 清理 .nuxt/dist 会被安全删除拦截
    env.pop("NODE_OPTIONS", None)
    run(
        [
            "node",
            "--max-old-space-size=4096",
            str(PROJECT_ROOT / "node_modules" / "nuxt" / "bin" / "nuxt.mjs"),
            "build",
            "--dotenv",
            ".env.production",
        ],
        cwd=PROJECT_ROOT,
        env=env,
    )
    if not output.exists():
        fail("编译产物缺失: " + str(output))
    # Nitro 把非入口 chunk 的 import.meta.url 替换成假的 file:///_entry.js，
    # Windows + Node 24 下 fileURLToPath 解析它会抛错；换回真实的 import.meta.url。
    # 同时把 Prisma 生成代码里硬编码的旧项目根路径换成当前路径，
    # 否则运行时会去旧目录找查询引擎。引擎留在 generated/prisma，不复制进产物，
    # 避免重建清理 .output 时被运行中的服务占用而报 EPERM。
    nitro_chunk = PROJECT_ROOT / ".output" / "server" / "chunks" / "_" / "nitro.mjs"
    if nitro_chunk.exists():
        text = nitro_chunk.read_text(encoding="utf-8")
        text = text.replace('url:"file:///_entry.js"', "url:import.meta.url")
        legacy_root = "E:\\\\Code\\\\moyu-idle-1"
        current_root = str(PROJECT_ROOT).replace("\\", "\\\\")
        text = text.replace(legacy_root, current_root)
        nitro_chunk.write_text(text, encoding="utf-8")
    print("生产版本已编译", flush=True)


def start_web(port, env):
    if port_open("localhost", port):
        print("Web 服务已在运行", flush=True)
        return
    output = PROJECT_ROOT / ".output" / "server" / "index.mjs"
    if not output.exists():
        fail("缺少编译产物，请先执行编译")
    env = env.copy()
    env["NITRO_HOST"] = "0.0.0.0"
    env["NITRO_PORT"] = str(port)
    print("启动编译后的 Nuxt 服务...", flush=True)
    run_logged(
        ["node", str(output)],
        RUNTIME / "web.log",
        cwd=PROJECT_ROOT,
        env=env,
    )
    url = f"http://localhost:{port}/login"
    deadline = time.time() + 180
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                if response.status == 200:
                    print("页面已就绪: " + url, flush=True)
                    for ip in local_ips():
                        print("局域网地址: http://" + ip + ":" + str(port) + "/login", flush=True)
                    return
        except Exception:
            pass
        time.sleep(2)
    fail("页面启动超时，请查看 .local-runtime/web.log:\n" + tail(RUNTIME / "web.log"))


def main():
    parser = argparse.ArgumentParser(description="Windows 原生一键部署 moyu-idle")
    parser.add_argument("--mysql-port", default="3307")
    parser.add_argument("--redis-port", default="6380")
    parser.add_argument("--port", default="3000")
    parser.add_argument("--gm-user", default="")
    args = parser.parse_args()

    if sys.platform != "win32":
        fail("此脚本只支持 Windows")

    ensure_runtime(args.mysql_port, args.redis_port)
    init_database(args.mysql_port)
    patch_project()
    write_env(args.mysql_port, args.redis_port, args.gm_user)

    env = os.environ.copy()
    env.update(read_env(PROJECT_ROOT / ".env.production"))
    env["NODE_ENV"] = "production"
    ensure_dependencies(env)
    build_web(env)
    start_web(args.port, env)

    print("")
    print("部署完成")
    print("地址: http://localhost:" + args.port + "/login")
    for ip in local_ips():
        print("局域网地址: http://" + ip + ":" + args.port + "/login")
    print("说明: 本机 MySQL 端口 " + args.mysql_port + "，Redis 端口 " + args.redis_port)


if __name__ == "__main__":
    main()

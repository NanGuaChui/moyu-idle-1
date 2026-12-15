#!/usr/bin/env python3
"""Windows 日常一键启动：启动 MySQL、Redis 和生产编译后的 Nuxt 服务。"""

import argparse
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEPLOY_SCRIPT = ROOT / "deploy-local.py"


def fail(message):
    print("错误: " + message, file=sys.stderr)
    raise SystemExit(1)


def load_deploy_module():
    if not DEPLOY_SCRIPT.exists():
        fail("缺少 " + str(DEPLOY_SCRIPT))
    spec = importlib.util.spec_from_file_location("moyu_deploy_local", DEPLOY_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description="启动本地 moyu-idle 生产版")
    parser.add_argument("--mysql-port", default="3307")
    parser.add_argument("--redis-port", default="6380")
    parser.add_argument("--port", default="3000")
    parser.add_argument("--rebuild", action="store_true", help="重新编译生产版本")
    args = parser.parse_args()

    if sys.platform != "win32":
        fail("此脚本只支持 Windows")

    env_file = ROOT / ".env.development"
    nuxt_pkg = ROOT / "node_modules" / "nuxt" / "package.json"
    if not env_file.exists() or not nuxt_pkg.exists():
        print("环境不完整，先执行完整部署脚本...", flush=True)
        result = subprocess.run([sys.executable, str(DEPLOY_SCRIPT)], cwd=ROOT)
        if result.returncode != 0:
            fail("完整部署失败，请查看上面的日志")

    deploy = load_deploy_module()
    deploy.patch_project()
    deploy.patch_nuxt_kit()
    deploy.ensure_runtime(args.mysql_port, args.redis_port)
    deploy.init_database(args.mysql_port)

    prod_env_file = ROOT / ".env.production"
    if not prod_env_file.exists():
        prod_env_file = ROOT / ".env"
    values = deploy.read_env(prod_env_file)
    if "DATABASE_URL" not in values:
        fail(str(prod_env_file) + " 缺少 DATABASE_URL")

    env = os.environ.copy()
    env.update(values)
    env["NODE_ENV"] = "production"
    output = ROOT / ".output" / "server" / "index.mjs"
    if args.rebuild or not output.exists():
        deploy.build_web(env)
    deploy.start_web(args.port, env)

    print("")
    print("服务已就绪")
    print("地址: http://localhost:" + args.port + "/login")
    for ip in deploy.local_ips():
        print("局域网地址: http://" + ip + ":" + args.port + "/login")
    print("停止服务: 关闭对应 node 进程；MySQL/Redis 会继续在后台运行")


if __name__ == "__main__":
    main()

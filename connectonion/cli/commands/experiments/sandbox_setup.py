"""Resolve trusted local inputs only after explicit confirmation. Never log their contents."""

import getpass
import json
import re
import warnings
from io import StringIO
from pathlib import Path

from dotenv.parser import parse_stream

from .... import environment

PRESETS = ("default", "python", "node", "video-render")
LIMIT = 65536


class SetupError(ValueError):
    """Only static, safe messages may reach the CLI."""


def read_text(path: str) -> str:
    source = Path(path).expanduser()
    if not source.is_file():
        raise SetupError("Expected a readable file. 请检查文件路径。")
    with source.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    if not data or len(data) > LIMIT or b"\0" in data:
        raise SetupError("Expected a nonempty UTF-8 file up to 64 KiB. 文件为空、过大或包含空字符。")
    return data.decode("utf-8")


def unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise SetupError("Duplicate setting. 同一来源中有重复设置。")
        result[name] = value
    return result


def assignments(items):
    pairs = []
    for item in items:
        name, sep, value = item.partition("=")
        if not sep:
            raise SetupError("Expected NAME=value. 请使用等号赋值。")
        pairs.append((name, value))
    return unique(pairs)


def template_data(template):
    if template in PRESETS:
        return template, {}, []
    data = json.loads(read_text(template), object_pairs_hook=unique)
    if not isinstance(data, dict) or set(data) - {"base", "env", "init"}:
        raise SetupError("Template accepts base, env and init only. 模板包含未知字段。")
    base = data.get("base", "default")
    env = data.get("env", {})
    init = data.get("init", "")
    if base not in PRESETS or not isinstance(env, dict) or not isinstance(init, str):
        raise SetupError("Invalid template. 请检查模板格式。")
    return base, env, [init] if init else []


def dotenv(path):
    pairs = []
    for binding in parse_stream(StringIO(read_text(path))):
        if binding.error or (binding.key and binding.value is None):
            raise SetupError("Invalid dotenv file. 请检查变量文件格式。")
        if binding.key:
            pairs.append((binding.key, binding.value))
    return unique(pairs)


def script_text(value):
    if value.startswith("cmd:"):
        return value[4:]
    if value.startswith("file:"):
        return read_text(value[5:])
    if value.startswith(("./", "../", "~/", "/")) or (len(value) < 256 and Path(value).is_file()):
        return read_text(value)
    return value


def check_name(name, *, public=False):
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,127}", name) or name.upper() in {
        "DAYTONA_API_KEY",
        "OPENONION_API_KEY",
    }:
        raise SetupError("Invalid or reserved variable name. 请检查变量名，禁止复制服务登录凭据。")
    if public and re.search(r"(?:^|_)(?:KEY|TOKEN|SECRET|PASSWORD|CREDENTIALS)$", name, re.I):
        raise SetupError("Use --secret, --copy-env or --secret-file for credentials. 请勿在命令行传入密钥值。")


def prompt(name):
    # getpass can otherwise fall back to echoing input on a non-terminal.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(f"Sandbox secret {name} (hidden): ")


def build_setup(template, init_script, env, env_file, secret, copy_env, secret_file, allow_network):
    base, ordinary, scripts = template_data(template)
    explicit = assignments(env)
    for name in ordinary.keys() | explicit.keys():
        check_name(name, public=True)
    # Dotenv stays private even when its keys have innocuous names.
    private = dotenv(env_file) if env_file else {}
    for name in private:
        check_name(name)
        ordinary.pop(name, None)
    for name in explicit:
        private.pop(name, None)
    ordinary.update(explicit)

    paths = assignments(secret_file)
    names = [*secret, *copy_env, *paths]
    if len(set(names)) != len(names) or set(names).intersection(ordinary):
        raise SetupError("Conflicting secret names. 密钥与其他变量重名。")
    for name in names:
        check_name(name)
        if name in private:
            raise SetupError("Conflicting secret names. 密钥与变量文件重名。")
    if init_script is not None:
        scripts.append(script_text(init_script))
    files = {name: read_text(path) for name, path in paths.items()}
    for name in copy_env:
        private[name] = environment.setting(name)
        if not private[name]:
            raise SetupError("Selected setting is missing. 找不到指定的环境变量。")
    for name in secret:
        private[name] = prompt(name)
    values = [*ordinary.values(), *private.values(), *files.values(), *scripts]
    if len(values) - len(scripts) > 64 or any(
        not isinstance(v, str) or "\0" in v or len(v.encode()) > LIMIT for v in values
    ):
        raise SetupError("Invalid or oversized setup input. 初始化参数无效或超限。")
    if not all(private.values()) or any(not script.strip() for script in scripts):
        raise SetupError("Empty credential or script. 密钥或脚本不能为空。")
    options = {
        "env": ordinary,
        "secrets": private,
        "secret_files": files,
        "init_scripts": scripts,
        "allow_network": allow_network,
    }
    if base != "default":
        options["template"] = base
    return {key: value for key, value in options.items() if value}

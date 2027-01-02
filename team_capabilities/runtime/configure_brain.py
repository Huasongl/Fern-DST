"""Choose the planner "brain" for all buddies: Codex CLI or any OpenAI-compatible API.

Usage:
  python configure_brain.py                 # interactive
  python configure_brain.py --show          # print current routing
  python configure_brain.py --provider deepseek [--model deepseek-flash] [--effort high] [--test]
Keys are stored as Windows *user* environment variables, never in team_config.json.
"""
from team_capabilities.paths import PROJECT_ROOT
import argparse, json, os, sys, urllib.request, urllib.error
from pathlib import Path

BASE = PROJECT_ROOT
CFG = BASE / "team_config.json"
EXAMPLE = BASE / "team_config.example.json"

PROVIDERS = {
    "codex":    dict(label="Codex CLI（需安装并登录 Codex）", type="codex"),
    "deepseek": dict(label="DeepSeek API", type="deepseek", url="https://api.deepseek.com/chat/completions",
                     model="deepseek-flash", effort="high", env="DEEPSEEK_API_KEY"),
    "qwen":     dict(label="千问 / 阿里云百炼 DashScope", type="openai",
                     url="https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
                     model="qwen-plus", env="DASHSCOPE_API_KEY"),
    "custom":   dict(label="其他 OpenAI 兼容接口（填写完整 /chat/completions 地址）", type="openai",
                     url="", model="", env="FERN_DST_API_KEY"),
}


def load():
    src = CFG if CFG.exists() else EXAMPLE
    return json.loads(src.read_text(encoding="utf-8-sig"))


def save(cfg):
    tmp = CFG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(CFG)


def set_user_env(name, value):
    os.environ[name] = value
    if os.name == "nt":
        import winreg, ctypes
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
        # broadcast WM_SETTINGCHANGE so new processes see it
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "Environment", 2, 2000, None)


def get_user_env(name):
    if os.environ.get(name):
        return os.environ[name]
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                return winreg.QueryValueEx(k, name)[0]
        except OSError:
            return None
    return None


def test_api(url, model, key, timeout=30, *, effort=None):
    body = {"model": model, "messages": [{"role": "user", "content": 'Reply with JSON {"ok": true}'}],
            "response_format": {"type": "json_object"}, "max_tokens": 20, "stream": False}
    if effort:
        body.update(reasoning_effort=effort, max_tokens=4096)
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
        return True, text.strip()[:80]
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:200]}"
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"


def apply(cfg, provider, url=None, model=None, env=None, *, effort=None):
    p = PROVIDERS[provider]
    d = dict(cfg.get("default_backend") or {})
    d["type"] = p["type"]
    if p["type"] == "codex":
        prev_codex = (cfg.get("default_backend") or {}).get("type") == "codex"
        d.update(command=None, api_url=None, session_mode="persistent",
                 model=model or (d.get("model") if prev_codex else None),
                 effort=d.get("effort") if prev_codex and d.get("effort") else "high")
    elif provider == "deepseek":
        d.update(api_url=url or p["url"], model=model or p["model"], api_key_env=env or p["env"],
                 command=None, effort=effort or p["effort"], session_mode="ephemeral")
    else:
        d.update(api_url=url, model=model, api_key_env=env, command=None, effort=None,
                 session_mode="ephemeral")
    d.setdefault("timeout", 120)
    cfg["default_backend"] = d
    for b in (cfg.get("buddies") or {}).values():
        b["backend"] = {"type": p["type"]}
        # load_config merges built-in per-character CLI presets before backend_for.
        # An explicit API selection must replace those model and effort values.
        if provider == "deepseek":
            b["backend"].update(model=d["model"], effort=d["effort"])
    return cfg


def show(cfg):
    d = cfg.get("default_backend") or {}
    print(f"默认大脑: type={d.get('type')} model={d.get('model')} url={d.get('api_url')} key_env={d.get('api_key_env')}")
    for slot, b in (cfg.get("buddies") or {}).items():
        print(f"  {slot} {b.get('name')}: {b.get('backend')}")


def ask(prompt, default=""):
    v = input(f"{prompt}" + (f" [{default}]" if default else "") + ": ").strip()
    return v or default


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=PROVIDERS)
    ap.add_argument("--effort", choices=("none","low","high","max"), help="DeepSeek 推理强度，默认 high")
    ap.add_argument("--url"); ap.add_argument("--model"); ap.add_argument("--key"); ap.add_argument("--env")
    ap.add_argument("--test", action="store_true"); ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    cfg = load()
    if a.show:
        show(cfg); return 0

    provider = a.provider
    if not provider:
        print("\n选择伙伴的大脑：")
        keys = list(PROVIDERS)
        for i, k in enumerate(keys, 1):
            print(f"  {i}  {PROVIDERS[k]['label']}")
        choice = ask("输入序号", "1")
        provider = keys[int(choice) - 1] if choice.isdigit() and 1 <= int(choice) <= len(keys) else "codex"
    p = PROVIDERS[provider]

    if a.effort and provider != "deepseek":
        ap.error("--effort 仅适用于 DeepSeek")
    if p["type"] == "codex":
        save(apply(cfg, provider, model=a.model))
        print("已设置为 Codex CLI。请确保已安装并登录 Codex。")
        show(cfg); return 0

    interactive = not a.provider
    url = a.url or (ask("接口地址", p["url"]) if interactive or not p["url"] else p["url"])
    model = a.model or (ask("模型名", p["model"]) if interactive or not p["model"] else p["model"])
    env = a.env or p["env"]
    if not url or not model:
        print("缺少接口地址或模型名。"); return 2
    key = a.key or get_user_env(env)
    if interactive:
        hint = "（已有，回车沿用）" if key else ""
        entered = input(f"API Key{hint}: ").strip()
        key = entered or key
    if not key:
        print(f"缺少 API Key（环境变量 {env}）。"); return 2
    set_user_env(env, key)
    save(apply(cfg, provider, url=url, model=model, env=env, effort=a.effort))
    print(f"已设置为 {p['label']}，Key 存于用户环境变量 {env}。")
    show(cfg)
    if a.test or interactive:
        ok, msg = test_api(url, model, key, effort=cfg["default_backend"]["effort"])
        print(("连通测试通过：" if ok else "连通测试失败：") + msg)
        return 0 if ok else 3
    return 0


if __name__ == "__main__":
    sys.exit(main())

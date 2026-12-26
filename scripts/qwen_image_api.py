"""Configure a local Qwen Image credential and generate non-destructive candidates."""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SECRET_PATH = ROOT / "data" / "qwen-image-credentials.dpapi"
ENDPOINT = "https://{workspace}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/images/generations"
MODEL = "qwen-image-3.0"

CANDIDATES = (
    (
        "a-watercolor",
        "Hand-painted botanical picture-book illustration in warm watercolor and gouache. "
        "Delicate visible paper grain, softly layered organic brushstrokes, gentle lively colors.",
    ),
    (
        "b-clay-toy",
        "Charming handcrafted soft-clay character illustration, tactile matte clay surfaces, "
        "rounded friendly shapes, delicate toy-like studio lighting, fine natural leaf detail.",
    ),
    (
        "c-cut-paper",
        "Bright refined cut-paper and colored-pencil editorial illustration, tidy layered paper "
        "shapes, lightly textured edges, crisp plant silhouette and warm cheerful colors.",
    ),
)

CABBAGE_BASE = (
    "Create a square 1024 by 1024 illustration for one edible botanical atlas card. "
    "The exact subject is one recognizable head cabbage (Brassica oleracea Capitata Group, "
    "结球甘蓝), shown as a complete compact round head with real layered broad leaves and "
    "tightly folded pale green inner leaves. It must clearly read as cabbage, not lettuce. "
    "Preserve a recognizable head-cabbage silhouette and leaf structure. Add a small festive "
    "red New Year scarf with a subtle gold knot. One single centered subject, generous safe "
    "margins, tidy isolated composition on a solid warm ivory background close to #FFF9EE, "
    "consistent with a Chinese-language mobile learning atlas card. Add only a few tiny gold "
    "sparkles in the background. No letters, text, Chinese characters, labels, watermark, "
    "extra objects, additional plants, plate, room, framing border, logos. "
)


def protect(raw: bytes, *, decrypt: bool = False) -> bytes:
    from backend.credentials import _protect

    return _protect(raw, decrypt=decrypt)


def save_config(workspace: str, key: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", workspace):
        raise ValueError("工作空间 ID 只能包含英文字母、数字、点、横线和下划线。")
    if not (key.isascii() and key.isprintable() and " " not in key and 20 <= len(key) <= 256):
        raise ValueError("API Key 格式无效，请检查复制内容和首尾空格。")
    SECRET_PATH.parent.mkdir(parents=True, exist_ok=True)
    encrypted = protect(json.dumps({"workspace": workspace, "key": key}).encode("utf-8"))
    tmp = SECRET_PATH.with_suffix(".dpapi.tmp")
    try:
        tmp.write_bytes(encrypted)
        tmp.replace(SECRET_PATH)
    finally:
        tmp.unlink(missing_ok=True)


def load_config() -> dict[str, str]:
    if sys.platform != "win32":
        raise RuntimeError("此入口使用 Windows DPAPI，请在配置时使用的 Windows 账户下运行。")
    try:
        data = json.loads(protect(SECRET_PATH.read_bytes(), decrypt=True))
    except FileNotFoundError:
        raise RuntimeError("尚未配置绘图 API，请先运行“配置Qwen绘图API.cmd”。") from None
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise RuntimeError("本机密钥无法读取，请用同一 Windows 账户重新配置。") from None
    if not isinstance(data, dict) or not all(isinstance(data.get(k), str) for k in ("workspace", "key")):
        raise RuntimeError("本机配置格式无效，请重新配置。")
    return data


def configure() -> None:
    workspace = input("百炼工作空间 ID（在百炼控制台的工作空间设置中查看）: ").strip()
    key = getpass.getpass("粘贴百炼 API Key（输入内容不会显示）: ").strip()
    save_config(workspace, key)
    print("配置已在当前 Windows 账户下加密保存。密钥不会上传到图鉴服务器或写入项目文本文件。")


def request_image(key: str, workspace: str, prompt: str, output: Path) -> None:
    if output.exists():
        raise FileExistsError(f"候选文件已存在，为避免覆盖而停止：{output}")
    url = ENDPOINT.format(workspace=workspace)
    body = json.dumps({
        "model": MODEL,
        "prompt": prompt,
        "n": 1,
        "size": "1024x1024",
        "response_format": "b64_json",
        "prompt_extend": False,
    }).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            result = json.loads(response.read())
    except urllib.error.HTTPError as error:
        # Provider errors may describe permissions or model availability. Never print the key.
        detail = error.read(800).decode("utf-8", errors="replace").replace(key, "[hidden]")
        raise RuntimeError(f"百炼请求失败（HTTP {error.code}）：{detail}") from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise RuntimeError(f"暂时无法完成绘图请求：{error}") from None

    data = result.get("data")
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise RuntimeError("百炼响应中没有可保存的候选图片。")
    encoded = data[0].get("b64_json")
    if not isinstance(encoded, str):
        raise RuntimeError("百炼未返回图片数据，请确认模型支持 b64_json 响应。")
    if encoded.startswith("data:"):
        encoded = encoded.partition(",")[2]
    if not encoded:
        raise RuntimeError("百炼返回的图片数据为空。")
    try:
        image = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise RuntimeError("百炼返回的图片数据无效。") from None
    if not image.startswith(b"\x89PNG\r\n\x1a\n"):
        raise RuntimeError("百炼返回的图片格式不是 PNG，未保存。")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(image)
    try:
        display_path = output.relative_to(ROOT)
    except ValueError:
        display_path = output
    print(f"已生成 {display_path}（{len(image) // 1024} KB）")


def generate_candidates() -> None:
    config = load_config()
    out_dir = ROOT / "deliverables" / "ui-redesign" / "candidates"
    for suffix, style in CANDIDATES:
        print(f"正在生成结球甘蓝候选 {suffix}…", flush=True)
        request_image(config["key"], config["workspace"], CABBAGE_BASE + style, out_dir / f"cabbage-{suffix}.png")


def generate_watercolor_character() -> None:
    config = load_config()
    prompt = (
        CABBAGE_BASE
        + "Create a cute children's picture-book mascot made from the cabbage itself, not a "
        "realistic cabbage with a tiny face added. The character's large friendly face is the "
        "main focal point and occupies about 40 percent of the visible cabbage width. Show the "
        "whole face clearly in the center with large expressive eyes, a warm open smile, and "
        "prominent rosy cheeks. Surround and frame the face with simplified, softly rounded "
        "watercolor cabbage leaves, with a clearly cabbage-shaped silhouette still visible. "
        "Hand-painted watercolor and gouache texture, storybook whimsy, bright gentle green, "
        "soft layered brushstrokes. Make the face and character silhouette immediately read as "
        "cute at small mobile-card size. Avoid photographic realism, realistic skin, tiny face, "
        "or an ordinary cabbage as the dominant focal point."
    )
    out = ROOT / "deliverables" / "ui-redesign" / "candidates" / "cabbage-d-watercolor-character.png"
    print("正在生成结球甘蓝水彩角色强化版…", flush=True)
    request_image(config["key"], config["workspace"], prompt, out)


def generate_botanical_collection() -> None:
    config = load_config()
    source = ROOT / "content" / "plants.json"
    with source.open(encoding="utf-8") as stream:
        plants = json.load(stream)
    output_dir = ROOT / ".cache" / "qwen-image-collection"
    output_dir.mkdir(parents=True, exist_ok=True)
    queue = [plant for plant in plants if plant["id"] != "cabbage"]
    for index, plant in enumerate(queue, start=1):
        plant_id = plant.get("id", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", plant_id):
            raise RuntimeError("植物卡片 ID 不适合安全地生成图片文件名。")
        destination = output_dir / f"{plant_id}.png"
        if destination.exists():
            print(f"[{index}/{len(queue)}] 已完成，跳过 {plant['name']}", flush=True)
            continue
        name = plant["name"]
        latin = plant.get("latin", "")
        part = plant.get("part", plant.get("organ", ""))
        prompt = (
            "Create one square 1024 by 1024, hand-painted watercolor and gouache children's "
            "picture-book mascot illustration for a Chinese edible-plant learning card. "
            f"The exact botanical subject is {name} ({latin}), showing its recognizable edible "
            f"part: {part}. Keep its correct plant form, characteristic silhouette, leaves, "
            "surface and colors clearly identifiable. Make the edible plant itself the cute "
            "character, not a human or animal. Give it a large, immediately visible friendly "
            "face occupying about 40 percent of the main subject, with expressive eyes, a warm "
            "smile and rosy cheeks. Use a small red Lunar New Year scarf or ribbon with one "
            "subtle gold accent, placed so it does not cover the identifying plant features. "
            "Gentle watercolor paper grain, softly layered brushstrokes, playful but botanical, "
            "cheerful fresh greens with natural color accents. One centered subject with generous "
            "safe margins on a simple warm ivory background close to #FFF9EE, matching a friendly "
            "mobile plant atlas. For tiny edible seeds or berries, show one neat small cluster and "
            "keep the face large and legible on the main cluster. No text, letters, labels, watermark, "
            "photographic realism, extra species, bouquet, plate, hands, room, framing border or logo."
        )
        print(f"[{index}/{len(queue)}] 正在生成 {name}…", flush=True)
        request_image(config["key"], config["workspace"], prompt, destination)
        time.sleep(1)


def generate_botanical_watercolor_collection() -> None:
    """Generate non-anthropomorphic watercolor art into a fresh resumable cache."""
    config = load_config()
    source = ROOT / "content" / "plants.json"
    with source.open(encoding="utf-8") as stream:
        plants = json.load(stream)
    output_dir = ROOT / ".cache" / "qwen-image-botanical-watercolor"
    output_dir.mkdir(parents=True, exist_ok=True)
    queue = [plant for plant in plants if plant["id"] != "cabbage"]
    for index, plant in enumerate(queue, start=1):
        plant_id = plant.get("id", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", plant_id):
            raise RuntimeError("植物卡片 ID 不适合安全地生成图片文件名。")
        destination = output_dir / f"{plant_id}.png"
        if destination.exists():
            print(f"[{index}/{len(queue)}] 已完成，跳过 {plant['name']}", flush=True)
            continue
        name = plant["name"]
        latin = plant.get("latin", "")
        part = plant.get("part", plant.get("organ", ""))
        prompt = (
            "Create a square 1024 by 1024 hand-painted watercolor and gouache botanical "
            "picture-book illustration for a Chinese edible-plant atlas card. "
            f"The exact subject is {name} ({latin}). Show its botanically recognizable form, "
            f"especially the edible part: {part}. Preserve the correct species silhouette, "
            "structure, characteristic leaves, surface and natural colors. Make the plant "
            "charming through soft painterly shapes and lively composition only. It is a "
            "botanical illustration, never a character or mascot. Use delicate paper grain, "
            "gentle layered watercolor brushstrokes, fresh greens with accurate natural color "
            "accents, and the same calm, warm storybook finish as a hand-painted cabbage "
            "illustration. One centered complete specimen with generous safe margins on a "
            "simple warm ivory background close to #FFF9EE, with only a few tiny tasteful "
            "gold sparkles. Keep identifying edible structures visible and easy to recognize "
            "at small mobile-card size. No eyes, eyebrows, nose, mouth, blush, face, face-like "
            "markings, scarf, clothing, human or animal traits, text, letters, labels, watermark, "
            "photorealism, plate, hands, room, border, logo, bouquet or unrelated species."
        )
        print(f"[{index}/{len(queue)}] 正在生成 {name}…", flush=True)
        request_image(config["key"], config["workspace"], prompt, destination)
        time.sleep(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("configure", "candidates", "watercolor-character", "illustrations", "botanical-watercolor"))
    action = parser.parse_args().action
    if action == "configure":
        configure()
    elif action == "candidates":
        generate_candidates()
    elif action == "watercolor-character":
        generate_watercolor_character()
    elif action == "botanical-watercolor":
        generate_botanical_watercolor_collection()
    else:
        generate_botanical_collection()


if __name__ == "__main__":
    try:
        main()
    except (FileExistsError, OSError, RuntimeError, ValueError) as error:
        print(f"错误：{error}", file=sys.stderr)
        raise SystemExit(1)

# @Author: SkyEye_FAST <skyeyefast@foxmail.com>
# @Copyright: Copyright (C) 2024 - 2025 SkyEye_FAST
"""Minecraft Language File Updater.

A script to update and filter Minecraft language files automatically.
"""

import hashlib
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Final
from zipfile import ZipFile

import requests as r
import orjson
from requests.exceptions import ReadTimeout, RequestException, SSLError

# Current absolute path
CURRENT_PATH: Final[Path] = Path(__file__).resolve().parent

# Language file directories
LANG_DIR_FULL: Final[Path] = CURRENT_PATH / "full"
LANG_DIR_VALID: Final[Path] = CURRENT_PATH / "valid"
LANG_DIR_FULL.mkdir(exist_ok=True)
LANG_DIR_VALID.mkdir(exist_ok=True)

MAX_RETRIES: Final[int] = 3  # Maximum retry attempts
MAX_WORKERS: Final[int] = 8  # Maximum parallel downloads


def get_response(url: str) -> r.Response | None:
    """Get HTTP response and handle exceptions and retry logic.

    Args:
        url (str): URL to request

    Returns:
        r.Response | None: Response object, or None if request fails

    """
    retries = 0
    while retries < MAX_RETRIES:
        try:
            resp = r.get(url, timeout=60)
            resp.raise_for_status()
            return resp
        except SSLError as e:
            if retries < MAX_RETRIES - 1:
                print(f"SSL Error encountered: {e}")
                print("Server access restricted, retrying in 15 seconds...")
                time.sleep(15)
            else:
                print(f"SSL Error encountered: {e}")
                print("Maximum retry attempts reached. Operation terminated.")
        except ReadTimeout as e:
            if retries < MAX_RETRIES - 1:
                print(f"Request timeout: {e}")
                print("Retrying in 5 seconds...")
                time.sleep(5)
            else:
                print(f"Request timeout: {e}")
                print("Maximum retry attempts reached. Operation terminated.")
        except RequestException as ex:
            print(f"Request error occurred: {ex}")
            break
        retries += 1
    return None


def check_sha1(file_path: Path, sha1: str) -> bool:
    """Verify file's SHA1 value.

    Args:
        file_path (Path): Path to the file
        sha1 (str): Expected SHA1 checksum

    Returns:
        bool: Whether verification passed

    """
    with file_path.open("rb") as f:
        return hashlib.file_digest(f, "sha1").hexdigest() == sha1


def get_file(url: str, file_name: str, file_path: Path, sha1: str) -> None:
    """Download file and verify SHA1 value.

    Args:
        url (str): File download URL
        file_name (str): File name
        file_path (Path): File save path
        sha1 (str): Expected SHA1 checksum

    """
    start_time = time.time()
    success = False

    for _ in range(MAX_RETRIES):
        resp = get_response(url)
        if resp is None:
            print(f"Failed to download {file_name}: No response received.")
            continue
        try:
            with open(file_path, "wb") as f:
                f.write(resp.content)
            size_in_bytes = file_path.stat().st_size
            size = (
                f"{round(size_in_bytes / 1048576, 2)} MB"
                if size_in_bytes > 1048576
                else f"{round(size_in_bytes / 1024, 2)} KB"
            )

            if check_sha1(file_path, sha1):
                print(f"File SHA1 checksum matches. File size: {size_in_bytes} B ({size})")
                success = True
                break
            print("File SHA1 checksum mismatch, retrying download.")
        except RequestException as e:
            print(f"Request error: {e}")
            sys.exit()

    elapsed_time = time.time() - start_time
    if success:
        print(f'File "{file_name}" downloaded successfully. Time elapsed: {elapsed_time:.2f} s.\n')
    else:
        sys.exit(f'Unable to download file "{file_name}". Time elapsed: {elapsed_time:.2f} s.')


# Get version_manifest_v2.json
version_manifest_path = CURRENT_PATH / "version_manifest_v2.json"
print('Retrieving content of version manifest "version_manifest_v2.json"...\n')
version_manifest_resp = get_response(
    "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
)
if version_manifest_resp is None:
    print("Failed to retrieve version manifest.")
    sys.exit()
version_manifest_json: dict[str, Any] = version_manifest_resp.json()

# Get version
VERSION: str = version_manifest_json["latest"]["snapshot"]
with open(CURRENT_PATH / "version.txt", "w", encoding="utf-8") as ver:
    ver.write(VERSION)
version_info: dict[str, Any] = next(
    (_ for _ in version_manifest_json["versions"] if _["id"] == VERSION), {}
)
if not version_info:
    print("Could not find the latest version in the version manifest.")
    sys.exit()
print(f"Selected version: {VERSION}\n")

# Get client.json
client_manifest_url: str = version_info["url"]
print(f"Fetching client manifest file '{client_manifest_url.rsplit('/', 1)[-1]}'...")
client_manifest_resp = get_response(client_manifest_url)
if client_manifest_resp is None:
    print("Failed to retrieve client manifest.")
    sys.exit()
client_manifest: dict[str, Any] = client_manifest_resp.json()

# Get asset index file
asset_index_url: str = client_manifest["assetIndex"]["url"]
print(f"Fetching asset index file '{asset_index_url.rsplit('/', 1)[-1]}'...\n")
asset_index_resp = get_response(asset_index_url)
if asset_index_resp is None:
    print("Failed to retrieve asset index.")
    sys.exit()
asset_index: dict[str, dict[str, str]] = asset_index_resp.json()["objects"]

# Get client JAR
client_url: str = client_manifest["downloads"]["client"]["url"]
client_sha1: str = client_manifest["downloads"]["client"]["sha1"]
client_path = LANG_DIR_FULL / "client.jar"
print(f"Downloading client Java archive 'client.jar' ({client_sha1})...")
get_file(client_url, "client.jar", client_path, client_sha1)

# Extract English (United States) language file
with ZipFile(client_path) as client:
    with client.open("assets/minecraft/lang/en_us.json") as content:
        with open(LANG_DIR_FULL / "en_us.json", "wb") as en:
            print("Extracting language file 'en_us.json' from client.jar...")
            en.write(content.read())

# Delete client JAR
print("Deleting client.jar...\n")
client_path.unlink()


def get_asset(asset_name: str, file_path: Path) -> None:
    """Download a game asset unless the local copy is already current.

    Args:
        asset_name (str): Asset name in the asset index
        file_path (Path): File save path

    """
    file_hash = asset_index[asset_name]["hash"]
    if file_path.exists() and check_sha1(file_path, file_hash):
        return
    print(f'Downloading "{asset_name}" ({file_hash})...')
    get_file(
        f"https://resources.download.minecraft.net/{file_hash[:2]}/{file_hash}",
        file_path.name,
        file_path,
        file_hash,
    )


# Get the in-game language list, which also defines the language order
pack_path = CURRENT_PATH / "pack.mcmeta"
get_asset("pack.mcmeta", pack_path)
pack_languages: dict[str, dict[str, Any]] = orjson.loads(pack_path.read_bytes())["language"]
pack_path.unlink()
LANG_LIST: Final[tuple[str, ...]] = tuple(pack_languages)

# Delete files of languages removed from the game
for lang_dir in (LANG_DIR_FULL, LANG_DIR_VALID):
    for lang_path in lang_dir.glob("*.json"):
        if lang_path.stem not in pack_languages:
            print(f'Deleting "{lang_dir.name}/{lang_path.name}"...')
            lang_path.unlink()

# Get language files
with ThreadPoolExecutor(MAX_WORKERS) as pool:
    list(
        pool.map(
            lambda lang: get_asset(f"minecraft/lang/{lang}.json", LANG_DIR_FULL / f"{lang}.json"),
            (lang for lang in LANG_LIST if lang != "en_us"),
        )
    )

# Define constants
VALID_PATTERN = re.compile(
    r"^(block\.minecraft\.[^.]*"
    r"|entity\.minecraft\.[^.]*"
    r"|item\.minecraft\.[^.]*"
    r"|item\.minecraft\.[^.]*\.effect\.[^.]*"
    r"|biome\..*"
    r"|effect\.minecraft\.[^.]*"
    r"|enchantment\.minecraft\..*"
    r"|upgrade\..*"
    r"|filled_map\..*"
    r"|trim_pattern\..*"
    r"|advancements\.[^.]*\.[^.]*\.title)$"
)

EXCLUSIONS: set[str] = {
    "block.minecraft.set_spawn",
    "enchantment.minecraft.sweeping",
    "entity.minecraft.falling_block_type",
    "filled_map.id",
    "filled_map.level",
    "filled_map.locked",
    "filled_map.scale",
    "filled_map.unknown",
}


def is_valid_key(translation_key: str) -> bool:
    """Determine if a translation key is valid.

    Args:
        translation_key (str): Key name to validate

    Returns:
        bool: Whether the key is valid

    """
    return (
        translation_key not in EXCLUSIONS
        and "pottery_shard" not in translation_key
        and bool(VALID_PATTERN.match(translation_key))
    )


# Modify language files and collect language metadata
languages: dict[str, dict[str, Any]] = {}
for lang_name in LANG_LIST:
    with open(LANG_DIR_FULL / f"{lang_name}.json", encoding="utf-8") as lang_file_in:
        data: dict[str, str] = orjson.loads(lang_file_in.read())
    languages[lang_name] = {
        "name": data["language.name"],
        "region": data["language.region"],
        "code": data["language.code"],
        "bidirectional": pack_languages[lang_name]["bidirectional"],
    }
    edited_data: dict[str, str] = {k: v for k, v in data.items() if is_valid_key(k)}
    with open(
        LANG_DIR_VALID / f"{lang_name}.json", "w", encoding="utf-8", newline="\n"
    ) as lang_file_out:
        json_str = orjson.dumps(
            edited_data,
            option=orjson.OPT_INDENT_2,
        ).decode('utf-8')
        lang_file_out.write(json_str)
    print(f'Valid strings extracted from "{lang_name}.json".')

# Generate languages.json
with open(CURRENT_PATH / "languages.json", "w", encoding="utf-8", newline="\n") as f:
    f.write(orjson.dumps(languages, option=orjson.OPT_INDENT_2).decode("utf-8"))

# Generate summary.json
summary = {"version": VERSION, "time": datetime.now().isoformat(), "files": {}}

for lang_name in LANG_LIST:
    file_path = LANG_DIR_FULL / f"{lang_name}.json"
    if file_path.exists():
        with file_path.open("rb") as f:
            sha1 = hashlib.file_digest(f, "sha1").hexdigest()
        size = file_path.stat().st_size
        summary["files"][f"{lang_name}.json"] = {"sha1": sha1, "size": size}

summary_path = CURRENT_PATH / "summary.json"
old_summary = None
if summary_path.exists():
    with open(summary_path, encoding="utf-8") as f:
        try:
            old_summary = orjson.loads(f.read())
        except Exception:
            old_summary = None

if old_summary is not None:
    old_files = old_summary.get("files", {})
    new_files = summary["files"]
    if old_files == new_files:
        print("\nNo changes detected in language files. Will not change summary.json.")
        sys.exit(0)

with open(summary_path, "w", encoding="utf-8", newline="\n") as f:
    json_str = orjson.dumps(
        summary,
        option=orjson.OPT_INDENT_2,
    ).decode('utf-8')
    f.write(json_str)
print("\nSummary generated successfully.")

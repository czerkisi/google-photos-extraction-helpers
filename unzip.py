#!/usr/bin/env python3
"""
Google Photos Takeout → SanDisk/Photos/<zip_name>/
* Includes parent folders containing 'Untitled' if they lead to 'Photos from 2015+'
* Only folders that contain "Photos from" anywhere in the path are copied
* Full original folder names are preserved
* Groups with JSON containing "fromPartnerSharing" are skipped
* Handles truncated .json, .suppl.json, and video+metadata-only cases
* Robust prefix matching for mismatched filenames
* NEW: Skip "Photos from 2014" or earlier (only 2015+ allowed)
* NEW: Include 'Untitled' folders in the path hierarchy
* Minimal output, zip deleted on success
"""
import os
import sys
import json
import shutil
import zipfile
import re
from pathlib import Path
from typing import Optional, Tuple, Dict, List, Set
from functools import lru_cache


# ----------------------------------------------------------------------
def get_photos_dir() -> Path:
    drive = Path("/Volumes/SanDisk")
    if not drive.exists():
        print("SanDisk not found. Mounted drives:")
        os.system("ls -1 /Volumes/ | grep -i san")
        sys.exit(1)
    photos = drive / "Photos"
    photos.mkdir(exist_ok=True)
    return photos


# ----------------------------------------------------------------------
MIN_YEAR = 2015  # Only allow 2015 and later


def is_year_allowed(path_str: str) -> bool:
    """Return True if path contains 'Photos from YYYY' where YYYY >= MIN_YEAR."""
    match = re.search(r'Photos from (\d{4})', path_str)
    if not match:
        return True  # No year? Allow (shouldn't happen)
    try:
        year = int(match.group(1))
        return year >= MIN_YEAR
    except ValueError:
        return True  # Invalid year? Allow


# ----------------------------------------------------------------------
@lru_cache(maxsize=None)
def should_skip_group(json_path: Path) -> bool:
    try:
        return 'fromPartnerSharing' in json_path.read_text(encoding='utf-8', errors='ignore')
    except Exception:
        return False


# ----------------------------------------------------------------------
def _exts(*exts):
    return {e.lower() for e in exts}


IMAGE_EXTS = _exts('.jpg','.jpeg','.png','.heic','.heif','.webp','.gif','.tiff','.tif','.bmp',
                   '.arw','.cr2','.cr3','.nef','.dng','.orf','.rw2','.raf','.sr2','.pef')
VIDEO_EXTS = _exts('.mp4','.mov','.m4v','.avi','.mkv','.webm','.3gp','.3g2','.wmv','.flv',
                   '.mpeg','.mpg','.m2ts','.mts','.ts')
METADATA_EXTS = _exts('.json', '.xmp', '.xml', '.aae')


# ----------------------------------------------------------------------
def normalize_name(name: str) -> str:
    name = name.lower()
    for suffix in ['.supplemental-metadata', '.suppl']:
        name = name.split(suffix)[0]
    return name.strip()


# ----------------------------------------------------------------------
def get_base_and_type(file: Path) -> Tuple[Optional[str], Optional[str], Optional[Path]]:
    orig_path = file
    suffix = file.suffix.lower()
    stem = file.stem

    # Handle .supplemental-metadata.json
    if len(file.suffixes) >= 2 and file.suffixes[-1].lower() == '.json':
        prev = file.suffixes[-2].lower()
        if 'supplemental-metadata' in prev or 'suppl' in prev:
            base = stem.rsplit(file.suffixes[-2], 1)[0]
            norm_base = normalize_name(base)
            return norm_base, 'json_sidecar', orig_path

    if suffix == '.json':
        norm_base = normalize_name(stem)
        return norm_base, 'json_potential', orig_path
    if suffix in IMAGE_EXTS:
        norm_base = normalize_name(stem)
        return norm_base, 'image', orig_path
    if suffix in VIDEO_EXTS:
        norm_base = normalize_name(stem)
        return norm_base, 'video', orig_path
    if suffix in METADATA_EXTS:
        norm_base = normalize_name(stem)
        return norm_base, 'metadata', orig_path

    return None, None, None


# ----------------------------------------------------------------------
def find_best_prefix_match(target_norm: str, candidates: List[str]) -> Optional[str]:
    if not target_norm or not candidates:
        return None
    matches = []
    for cand in candidates:
        min_len = min(len(target_norm), len(cand))
        for i in range(min_len, 0, -1):
            if target_norm[:i] == cand[:i]:
                matches.append((i, cand))
                break
    if not matches:
        return None
    return max(matches, key=lambda x: x[0])[1]


# ----------------------------------------------------------------------
def group_files(files: List[Path]) -> Dict[str, Dict]:
    by_norm_base: Dict[str, List[Tuple[str, Path]]] = {}
    potential_jsons: List[Tuple[str, Path]] = []

    for f in files:
        norm_base, typ, path = get_base_and_type(f)
        if not norm_base or not typ:
            continue
        if typ in {'image', 'video', 'json_sidecar', 'metadata'}:
            by_norm_base.setdefault(norm_base, []).append((typ, path))
        elif typ == 'json_potential':
            potential_jsons.append((norm_base, path))

    groups: Dict[str, Dict] = {}
    for norm_base, items in by_norm_base.items():
        group = {}
        for typ, path in items:
            if typ == 'json_sidecar':
                group['metadata'] = path
            elif typ == 'image':
                group['image'] = path
            elif typ == 'video':
                group['video'] = path
            elif typ == 'metadata':
                group.setdefault('extra_metadata', []).append(path)
        if group:
            groups[norm_base] = group

    used_media_bases = set(groups.keys())
    available_media_bases = [
        b for b in by_norm_base.keys()
        if any(t in {'image', 'video'} for t, _ in by_norm_base[b])
    ]

    for json_norm, json_path in potential_jsons:
        if json_norm in used_media_bases:
            if 'metadata' not in groups[json_norm]:
                groups[json_norm]['metadata'] = json_path
            continue
        match = find_best_prefix_match(json_norm, available_media_bases)
        if match and len(json_norm) >= 10:
            if match not in groups:
                groups[match] = {}
            groups[match]['metadata'] = json_path
            used_media_bases.add(match)

    return groups


# ----------------------------------------------------------------------
def get_required_paths(members: List[str]) -> Set[str]:
    """
    Return all paths (dirs + files) that are either:
    - Direct match: contains 'Photos from 2015+'
    - Ancestor of such a path (including 'Untitled' folders)
    """
    required = set()
    target_dirs = []

    for m in members:
        if 'Photos from' in m and is_year_allowed(m):
            target_dirs.append(m)

    for path in target_dirs:
        parts = path.split('/')
        for i in range(1, len(parts) + 1):
            ancestor = '/'.join(parts[:i])
            if ancestor:  # skip empty
                required.add(ancestor)

    return required


# ----------------------------------------------------------------------
def process_zip(zip_path: Path, photos_dir: Path):
    zip_name = zip_path.stem
    target_root = photos_dir / zip_name
    target_root.mkdir(exist_ok=True)
    temp_dir = zip_path.with_suffix('.extracting')

    try:
        with zipfile.ZipFile(zip_path, 'r') as zf:
            all_members = zf.namelist()

            # Find all 'Photos from 2015+' folders
            photo_from_paths = [m for m in all_members if (('Photos from' in m and is_year_allowed(m)) or 'Untitled' in m)]
            if not photo_from_paths:
                reason = "No 'Photos from 2015+' content"
                if any('Photos from' in m for m in all_members):
                    reason += " (only pre-2015 found)"
                print(f" {reason} → skipping")
                zip_path.unlink()
                return

            # Get all required paths (ancestors + targets)
            required_paths = get_required_paths(all_members)

            # Filter members to extract
            members_to_extract = [m for m in all_members if m in required_paths]

            if temp_dir.exists():
                shutil.rmtree(temp_dir)
            zf.extractall(path=temp_dir, members=members_to_extract)

            # Walk and copy
            for root, _, files in os.walk(temp_dir):
                cur_dir = Path(root)
                rel_path = cur_dir.relative_to(temp_dir)
                dest_dir = target_root / rel_path
                dest_dir.mkdir(parents=True, exist_ok=True)

                file_paths = [cur_dir / f for f in files]
                if not file_paths:
                    continue

                groups = group_files(file_paths)
                for base, parts in groups.items():
                    json_file = parts.get('metadata')
                    if json_file and should_skip_group(json_file):
                        continue

                    for src in parts.values():
                        if isinstance(src, list):
                            for s in src:
                                dst = dest_dir / s.name
                                if dst.exists():
                                    dst.unlink()
                                shutil.move(str(s), str(dst))
                        else:
                            dst = dest_dir / src.name
                            if dst.exists():
                                dst.unlink()
                            shutil.move(str(src), str(dst))

            shutil.rmtree(temp_dir, ignore_errors=True)
            zip_path.unlink()
            print(" Done")

    except Exception as e:
        print(f" Failed ({e})")
        if temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)


# ----------------------------------------------------------------------
def main():
    src = Path.cwd()
    dest = get_photos_dir()
    zips = sorted(src.glob("*.zip"))
    total = len(zips)
    if not total:
        print("No .zip files found.")
        return

    print(f"Processing {total} zip(s) → {dest}/<zip_name>/")
    print("Only folders containing 'Photos from 2015+' are copied.")
    print("Includes 'Untitled' folders in the path hierarchy.")
    print("Handles truncated JSON, .suppl.json, and video-only + metadata cases.\n")

    if input("Continue? (y/N): ").strip().lower() != 'y':
        print("Cancelled.")
        return

    for i, z in enumerate(zips, 1):
        print(f"[{i}/{total}] {z.name}...", end="")
        process_zip(z, dest)

    print(f"\nAll done. {total} zip(s) processed and deleted.")


if __name__ == "__main__":
    main()
#!/usr/bin/env python3
import os
import shutil
import subprocess
from pathlib import Path
from collections import defaultdict

# Configuration
CHUNK_SIZE_MB = 100
DEST_DIR = Path("/Volumes/Sandisk/Temp")
CURRENT_DIR = Path.cwd()

def ensure_dest_dir():
    DEST_DIR.mkdir(parents=True, exist_ok=True)
    if not DEST_DIR.is_dir():
        raise RuntimeError(f"Destination directory {DEST_DIR} is not accessible or not a directory.")

def split_zip(zip_path):
    ensure_dest_dir()
    zip_name = zip_path.stem
    chunk_prefix = f"{zip_name}.part"
    chunk_path_pattern = DEST_DIR / f"{chunk_prefix}"
    print(f"Splitting {zip_path.name} into {CHUNK_SIZE_MB}MB chunks...")
    subprocess.run([
        "split", "-b", f"{CHUNK_SIZE_MB}m", str(zip_path), str(chunk_path_pattern)
    ], check=True)
    chunks = sorted(DEST_DIR.glob(f"{chunk_prefix}*"))
    print(f"Created {len(chunks)} chunks in {DEST_DIR}")
    return chunks

def split_all_zips():
    zip_files = list(CURRENT_DIR.glob("*.zip"))
    if not zip_files:
        print("No .zip files found in current directory.")
        return
    all_chunks = []
    for zip_file in zip_files:
        chunks = split_zip(zip_file)
        all_chunks.extend(chunks)
    print(f"\nAll done. {len(all_chunks)} chunks created in {DEST_DIR}")

def list_chunks():
    chunks = sorted(DEST_DIR.glob("*.part*"))
    if not chunks:
        print("No chunks found in destination.")
        return []
    # print(f"Found {len(chunks)}} chunks:")
    for i, chunk in enumerate(chunks, 1):
        size_mb = chunk.stat().st_size / (1024*1024)
        print(f" {i:3d}. {chunk.name} ({size_mb:.1f} MB)")
    return chunks

def move_chunks_back(indices):
    chunks = list_chunks()
    if not chunks:
        return
    to_move = []
    for idx in indices:
        if 1 <= idx <= len(chunks):
            to_move.append(chunks[idx - 1])
        else:
            print(f"Invalid index: {idx}")
    if not to_move:
        print("No valid chunks selected.")
        return
    moved = []
    for chunk in to_move:
        dest = CURRENT_DIR / chunk.name
        shutil.move(str(chunk), str(dest))
        print(f"Moved {chunk.name} -> {dest}")
        moved.append(dest)
    print(f"\nMoved {len(moved)} chunk(s) back.")
    try_reconstruct(moved)

# ----------------------------------------------------------------------
# NEW: Smart sequential download & reconstruct (one ZIP at a time)
# ----------------------------------------------------------------------
def download_everything_back_sequential():
    """Move all chunks back, but rebuild ONE ZIP at a time."""
    all_chunks = sorted(DEST_DIR.glob("*.part*"))
    if not all_chunks:
        print("No chunks to download back.")
        return

    # Group by base name (e.g. 'takeout-2025')
    groups = defaultdict(list)
    for chunk in all_chunks:
        if ".part" in chunk.name:
            base = chunk.stem.split(".part")[0]
            groups[base].append(chunk)

    if not groups:
        print("No valid chunk groups found.")
        return

    print(f"Found {len(groups)} ZIP(s) to rebuild: {', '.join(sorted(groups.keys()))}")
    print("Processing one ZIP at a time...\n")

    reconstructed = 0
    for base, chunks_in_dest in sorted(groups.items()):
        print(f"Processing: {base}.zip → {len(chunks_in_dest)} chunk(s) in destination")

        # Move ALL chunks for this ZIP back
        moved = []
        for chunk in chunks_in_dest:
            dest = CURRENT_DIR / chunk.name
            shutil.move(str(chunk), str(dest))
            moved.append(dest)
        print(f"  → Moved {len(moved)} chunks back")

        # Reconstruct if complete
        local_chunks = sorted(CURRENT_DIR.glob(f"{base}.part*"))
        if not local_chunks:
            print(f"  → No local chunks found for {base}.zip")
            continue

        print(f"  → Reconstructing {base}.zip from {len(local_chunks)} chunks...")
        output_zip = CURRENT_DIR / f"{base}.zip"
        try:
            with open(output_zip, 'wb') as outfile:
                for chunk in local_chunks:
                    with open(chunk, 'rb') as infile:
                        outfile.write(infile.read())
                    chunk.unlink()  # delete after use
            print(f"  → Reconstructed: {output_zip.name}")
            reconstructed += 1
        except Exception as e:
            print(f"  → Failed to reconstruct {base}.zip: {e}")

        print()  # blank line between ZIPs

    print(f"All done. Reconstructed {reconstructed} ZIP(s).")

# ----------------------------------------------------------------------
# Old try_reconstruct (kept for Option 2)
# ----------------------------------------------------------------------
def try_reconstruct(moved_files):
    groups = defaultdict(list)
    for f in moved_files:
        if ".part" in f.name:
            base = f.stem.split(".part")[0]
            groups[base].append(f)

    reconstructed = 0
    for base, files in groups.items():
        remaining_in_dest = list(DEST_DIR.glob(f"{base}.part*"))
        if remaining_in_dest:
            print(f"\nStill need {len(remaining_in_dest)} chunk(s) for {base}.zip")
            continue

        local_chunks = sorted(CURRENT_DIR.glob(f"{base}.part*"))
        if not local_chunks:
            continue

        print(f"\nReconstructing {base}.zip from {len(local_chunks)} chunks...")
        output_zip = CURRENT_DIR / f"{base}.zip"
        try:
            with open(output_zip, 'wb') as outfile:
                for chunk in local_chunks:
                    with open(chunk, 'rb') as infile:
                        outfile.write(infile.read())
                    chunk.unlink()
            print(f"Reconstructed: {output_zip.name}")
            reconstructed += 1
        except Exception as e:
            print(f"Failed to reconstruct {base}.zip: {e}")

    if reconstructed == 0:
        print("\nNo complete ZIPs to reconstruct yet.")

# ----------------------------------------------------------------------
def main():
    print(f"Current directory: {CURRENT_DIR}")
    print(f"Destination: {DEST_DIR}\n")

    while True:
        print("\n" + "="*60)
        print("1. Split all .zip files into chunks")
        print("2. Move chunks back (select by number)")
        print("3. List chunks in destination")
        print("4. Exit")
        print("5. Download everything back (one ZIP at a time)")
        print("="*60)
        choice = input("\nChoose an option (1-5): ").strip()

        if choice == '1':
            split_all_zips()

        elif choice == '2':
            chunks = list_chunks()
            if chunks:
                print("\nEnter space-separated indices (e.g., 1 3 5) or 'all':")
                sel = input("> ").strip()
                if sel.lower() == 'all':
                    indices = list(range(1, len(chunks) + 1))
                else:
                    try:
                        indices = [int(x) for x in sel.split()]
                    except:
                        print("Invalid input.")
                        continue
                move_chunks_back(indices)

        elif choice == '3':
            list_chunks()

        elif choice == '4':
            print("Goodbye!")
            break

        elif choice == '5':
            confirm = input("\nDownload ALL chunks and rebuild one ZIP at a time? (y/N): ").strip().lower()
            if confirm == 'y':
                download_everything_back_sequential()

        else:
            print("Invalid choice. Please select 1-5.")

if __name__ == "__main__":
    main()
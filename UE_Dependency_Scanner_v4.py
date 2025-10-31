import os, re, sys, pathlib, shutil, datetime, json

# ---------- Utility ----------
def extract_refs(filepath: str):
    """Return all '/Game/...' references from a .uasset or .umap file."""
    try:
        with open(filepath, "rb") as f:
            data = f.read()
        text = data.decode("latin-1", errors="ignore")
        return sorted(set(re.findall(r"/Game/[A-Za-z0-9_/.\-]+", text)))
    except Exception:
        return []

def timestamp():
    return datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")

def log_path(out_dir, label):
    return os.path.join(out_dir, f"{label}_{timestamp()}.txt")

def write_log_entry(log_file, text):
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(text + "\n")

# ---------- Persistent settings ----------
def get_settings_path(project_dir):
    return os.path.join(project_dir, "_DependencyLogs", "settings.json")

def load_last_output(project_dir):
    settings_file = get_settings_path(project_dir)
    if os.path.isfile(settings_file):
        try:
            with open(settings_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("last_output", "")
        except Exception:
            return ""
    return ""

def save_last_output(project_dir, path):
    settings_file = get_settings_path(project_dir)
    os.makedirs(os.path.dirname(settings_file), exist_ok=True)
    with open(settings_file, "w", encoding="utf-8") as f:
        json.dump({"last_output": path}, f)

# ---------- Reference resolver ----------
def resolve_references(base_content, initial_files, log_file, depth=2, include_missing_refs=False):
    """
    Return all existing absolute paths for /Game/ references.
    Logs missing ones and optionally attempts to gather missing references of referenced items.
    """
    resolved, missing = set(), set()
    queue = list(initial_files)
    seen = set(queue)

    for level in range(depth):
        new_refs = []
        for src in queue:
            refs = extract_refs(src)
            for r in refs:
                rel = r.replace("/Game/", "").replace("/", os.sep)
                found = False
                for ext in (".uasset", ".umap"):
                    p = os.path.join(base_content, rel + ext)
                    if os.path.isfile(p):
                        if p not in resolved:
                            resolved.add(p)
                            new_refs.append(p)
                        found = True
                if not found:
                    missing.add(r)
        queue = [r for r in new_refs if r not in seen]
        seen.update(queue)

    # Optional deep search for missing refs of references
    if include_missing_refs and resolved:
        extra_refs = resolve_references(base_content, list(resolved), log_file, depth=1)
        resolved.update(extra_refs)

    if missing:
        write_log_entry(log_file, "\n--- Missing References ---")
        print("\n[MISSING REFERENCES]")
        for m in sorted(missing):
            print(" ", m)
            write_log_entry(log_file, f"Missing: {m}")
        write_log_entry(
            log_file,
            "\nThese files might need to be imported manually "
            "for this asset to function properly.\n"
        )

    return sorted(resolved)

# ---------- Copy handler ----------
def copy_files(files_to_copy, src_content, dest_content, log_file):
    copied = 0
    for src in files_to_copy:
        rel = os.path.relpath(src, src_content)
        dest = os.path.join(dest_content, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(src, dest)
        copied += 1
        print("Copied:", rel)
        write_log_entry(log_file, f"Copied: {rel}")
    return copied

# ---------- Output directory confirmation ----------
def get_output_directory(project_dir):
    last_out = load_last_output(project_dir)
    if last_out and os.path.isdir(os.path.join(last_out, "Content")):
        print(f"\nLast used destination: {last_out}")
        confirm = input("Use this destination again? (y/n): ").lower()
        if confirm == "y":
            return last_out
    new_out = input("\nEnter NEW PROJECT ROOT directory path: ").strip('" ')
    while not os.path.isdir(os.path.join(new_out, "Content")):
        print("[ERROR] Invalid Unreal project root. Must contain a 'Content' folder.")
        new_out = input("Enter a valid NEW PROJECT ROOT directory path: ").strip('" ')
    save_last_output(project_dir, new_out)
    return new_out

# ---------- Copy a single asset ----------
def copy_asset(content_dir: str, out_dir: str, project_dir: str):
    name = input("\nEnter filename (without extension): ").strip()
    if not name:
        print("No name entered.")
        return

    print(f"\n[SEARCHING] Looking for '{name}' in {content_dir} ...")
    matches = []
    for root, _, files in os.walk(content_dir):
        for f in files:
            if f.lower().startswith(name.lower() + "."):
                matches.append(os.path.join(root, f))
    if not matches:
        print(f"No matches found for '{name}'.")
        return

    print("\nMatches found:")
    for i, m in enumerate(matches, 1):
        rel = os.path.relpath(m, content_dir)
        print(f" {i}. /Content/{rel}")

    try:
        idx = int(input("Select a file number to copy: ")) - 1
        src_file = matches[idx]
    except (ValueError, IndexError):
        print("Invalid selection.")
        return

    rel_path = os.path.relpath(src_file, content_dir)
    print(f"\nYou selected: /Content/{rel_path}")
    if input("Confirm this file? (y/n): ").lower() != "y":
        print("Canceled.")
        return

    dest_root = get_output_directory(project_dir)
    dest_content = os.path.join(dest_root, "Content")

    log_file = log_path(out_dir, "CopyFileTask")
    write_log_entry(log_file, f"Operation: Copy single asset\nSource: {src_file}\nDestination: {dest_content}\n")

    include_missing_refs = input(
        "Also include missing references of referenced items? (y/n): "
    ).lower() == "y"

    refs_resolved = resolve_references(content_dir, [src_file], log_file, depth=3, include_missing_refs=include_missing_refs)
    files_to_copy = sorted(set([src_file] + refs_resolved))

    print(f"\n[SUMMARY] {len(files_to_copy)} files to copy.\n")
    for f in files_to_copy:
        print(" /Content/" + os.path.relpath(f, content_dir))

    if input("\nProceed with copy preserving structure? (y/n): ").lower() != "y":
        print("Canceled.")
        return

    copied = copy_files(files_to_copy, content_dir, dest_content, log_file)
    write_log_entry(log_file, f"\nCopied {copied} files.\n[Task Complete {timestamp()}]\n")
    print(f"\n[COPY COMPLETE] {copied} files copied.\nLog saved to:\n{log_file}")

# ---------- Copy full folder ----------
def copy_directory(content_dir: str, out_dir: str, project_dir: str):
    folders = sorted(
        [f for f in os.listdir(content_dir)
         if os.path.isdir(os.path.join(content_dir, f))],
        key=str.lower
    )
    if not folders:
        print("No subfolders found.")
        return
    print("\nSubfolders:")
    for i, name in enumerate(folders, 1):
        print(f" {i}. {name}")
    try:
        idx = int(input("Select folder number to copy: ")) - 1
        folder = os.path.join(content_dir, folders[idx])
    except (ValueError, IndexError):
        print("Invalid selection.")
        return

    print(f"\nYou selected folder: {folder}")
    if input("Confirm copy of entire folder and dependencies? (y/n): ").lower() != "y":
        print("Canceled.")
        return

    dest_root = get_output_directory(project_dir)
    dest_content = os.path.join(dest_root, "Content")

    log_file = log_path(out_dir, "CopyFolderTask")
    write_log_entry(log_file, f"Operation: Copy full folder\nSource: {folder}\nDestination: {dest_content}\n")

    primary_files = []
    for root, _, files in os.walk(folder):
        for f in files:
            if f.endswith((".uasset", ".umap")):
                primary_files.append(os.path.join(root, f))

    include_missing_refs = input(
        "Also include missing references of referenced items? (y/n): "
    ).lower() == "y"

    refs = resolve_references(content_dir, primary_files, log_file, depth=3, include_missing_refs=include_missing_refs)
    all_files = sorted(set(primary_files + refs))

    print(f"\n[SUMMARY] {len(all_files)} files to copy.\n")
    for f in all_files:
        print(" /Content/" + os.path.relpath(f, content_dir))

    if input("\nProceed with copy preserving structure? (y/n): ").lower() != "y":
        print("Canceled.")
        return

    copied = copy_files(all_files, content_dir, dest_content, log_file)
    write_log_entry(log_file, f"\nCopied {copied} files.\n[Task Complete {timestamp()}]\n")
    print(f"\n[COPY COMPLETE] {copied} files copied.\nLog saved to:\n{log_file}")

# ---------- Scan ----------
def scan_folder_option(content_dir, out_dir):
    folder = input("Enter relative subfolder to scan (or press Enter for full Content): ").strip()
    target = os.path.join(content_dir, folder) if folder else content_dir
    if not os.path.isdir(target):
        print("[ERROR] Invalid folder.")
        return
    scan_folder(target, out_dir)

def scan_folder(target_dir: str, out_dir: str):
    out_file = os.path.join(out_dir, f"{os.path.basename(target_dir)}.txt")
    print(f"\n[SCAN] {target_dir}\n[OUT]  {out_file}")
    with open(out_file, "w", encoding="utf-8") as log:
        for root, _, files in os.walk(target_dir):
            for file in files:
                if file.endswith((".uasset", ".umap")):
                    path = os.path.join(root, file)
                    refs = extract_refs(path)
                    if refs:
                        log.write(f"[{file}]\n")
                        log.write("\n".join(refs) + "\n\n")
    print(f"[DONE] {out_file}\n")

# ---------- Main ----------
def main():
    project_dir = os.getcwd()
    content_dir = os.path.join(project_dir, "Content")
    if not os.path.isdir(content_dir):
        print("[ERROR] Content folder not found.")
        sys.exit(1)

    out_dir = os.path.join(project_dir, "_DependencyLogs")
    pathlib.Path(out_dir).mkdir(exist_ok=True)

    print("==========================================")
    print(" Unreal Dependency Scanner & Asset Copier ")
    print("==========================================")
    print(f"Project : {project_dir}")
    print(f"Content : {content_dir}")
    print(f"Logs    : {out_dir}")
    print("==========================================")

    while True:
        print("\n1. Scan ALL content")
        print("2. Scan specific folder")
        print("3. Copy single asset (with dependencies)")
        print("4. Copy entire folder (with dependencies)")
        print("5. Exit")
        choice = input("Select option (1-5): ").strip()

        if choice == "1":
            scan_folder(content_dir, out_dir)
        elif choice == "2":
            scan_folder_option(content_dir, out_dir)
        elif choice == "3":
            copy_asset(content_dir, out_dir, project_dir)
        elif choice == "4":
            copy_directory(content_dir, out_dir, project_dir)
        elif choice == "5":
            break
        else:
            print("Invalid selection.")

        if input("\nPerform another action? (y/n): ").lower() != "y":
            break

    print("\nAll tasks complete. Logs stored in:", out_dir)

if __name__ == "__main__":
    main()

import sqlite3, os, subprocess, json, argparse, shutil, tomllib, tomli_w, time, threading
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from importlib.resources import files

from rich.console import Console
from rich.syntax import Syntax
from rich.table import Table
from rich.rule import Rule
from rich.prompt import IntPrompt
from rich.progress import Progress, TextColumn, BarColumn, TaskProgressColumn, TimeRemainingColumn

STREAM_TITLE = "Stereo (Boosted Dialogue)"
SUPPORTED_EXTENSIONS = [".mkv", ".mp4"]
ARCHIVE_FOLDER_NAME = "fott_archive"

console = Console(highlight=False)

def _symbols() -> dict[str, str]:
    """Unicode status symbols, or ASCII ones when the output encoding can't show them (e.g. cp1252 when redirected on Windows)."""
    fancy = {"info": "•", "ok": "✔", "warn": "!", "err": "✖", "skip": "⏭"}
    try:
        "".join(fancy.values()).encode(console.encoding)
        return fancy
    except (UnicodeEncodeError, LookupError):
        return {"info": "*", "ok": "+", "warn": "!", "err": "x", "skip": ">"}

SYM = _symbols()

def info(msg: str):
    console.print(f"[cyan]{SYM['info']}[/] {msg}")

def success(msg: str):
    console.print(f"[green]{SYM['ok']}[/] {msg}")

def warn(msg: str):
    console.print(f"[yellow]{SYM['warn']}[/] [yellow]{msg}[/]")

def error(msg: str):
    console.print(f"[red]{SYM['err']}[/] [red]{msg}[/]")

def main():
    args = init_args()
    config = load_config()

    if args.set_config:
        set_config_path(config, args.set_config)
        return

    if args.config:
        config_path = Path(config["config"].get("path"))
        show_config(Path(config_path))
        return

    db_path = Path(config["database"]["path"])
    dbcon = init_db(db_path)
    if args.verbose:
        console.print(f"[dim]Database: {db_path}[/]", soft_wrap=True)

    target = Path.cwd() if args.target_dir == "" else Path(args.target_dir)
    if not target.exists():
        error(f"Path not found: {target}")
        return 1
    video_files = collect_files(target)

    if not video_files:
        warn(f"No supported video files found in {target} (looking for {', '.join(SUPPORTED_EXTENSIONS)})")
        return

    if not check_dependencies():
        return 1

    mode = "Scanning" if args.scan else "Dry run of" if args.dry else "Converting"
    noun = "file" if len(video_files) == 1 else "files"
    console.print(Rule(f"[bold]fott[/] · {mode} {len(video_files)} {noun}", style="cyan"))
    if args.verbose:
        console.print(f"[dim]Target: {target.absolute()}[/]", soft_wrap=True)
    if args.force:
        warn("Force enabled: previously converted files will be converted again")

    started = time.monotonic()
    if args.scan: results = scan_directory(dbcon, video_files)
    else: results = convert_directory(dbcon, video_files, args)
    print_summary(results, time.monotonic() - started)

    if results["cancelled"]: return 130
    if results["failed"]: return 1
    return 0

def check_dependencies() -> bool:
    missing = [tool for tool in ("ffmpeg", "ffprobe") if shutil.which(tool) is None]
    if missing:
        error(f"Could not find {' and '.join(missing)} on your PATH")
        console.print("  Install ffmpeg (includes ffprobe), then open a new terminal:")
        console.print("    [bold]winget install -e --id Gyan.FFmpeg[/]  [dim](Windows)[/]")
        console.print("  [dim]Other platforms: https://www.ffmpeg.org/download.html[/]")
        return False
    return True

SUMMARY_LABELS = [
    # (key, label, style)
    ("converted", "converted", "green"),
    ("dry_run", "passed dry run", "green"),
    ("added", "added to database", "green"),
    ("skipped", "skipped (already done)", "yellow"),
    ("not_found", "no converted stream", "yellow"),
    ("no_surround", "no 5.1 audio", "yellow"),
    ("failed", "failed", "red"),
    ("cancelled", "cancelled", "red"),
]

def print_summary(results: Counter, elapsed: float):
    parts = [f"[{style}]{results[key]} {label}[/]" for key, label, style in SUMMARY_LABELS if results[key]]
    minutes, seconds = divmod(int(elapsed), 60)
    duration = f"{minutes}m {seconds:02d}s" if minutes else f"{elapsed:.1f}s"
    console.print()
    console.print(Rule(style="cyan"))
    console.print("  ·  ".join(parts) + f"  [dim]({duration})[/]")

def collect_files(target: Path) -> list[Path]:
    """Return the supported video files at target (a single file or a directory), sorted by name."""
    if target.is_file():
        candidates = [target]
    else:
        candidates = sorted(p for p in target.iterdir() if p.is_file())
    return [p for p in candidates if p.suffix.lower() in SUPPORTED_EXTENSIONS]

def show_config(config_path: Path):
    console.print(f"[bold]Config:[/] {config_path}\n", soft_wrap=True)
    console.print(Syntax(config_path.read_text(encoding="utf-8"), "toml", theme="ansi_dark", background_color="default"))

def load_config():
    data = (files("fott") / "config.toml").read_text()
    template_config = tomllib.loads(data)

    config_path = Path(os.path.expandvars(template_config.get("config").get("path")))

    # Check if base config already exists if not create it
    if not config_path.is_file():
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.touch()
        with open(config_path, "w") as f:
            f.write(data)

    # Open the base config
    with open(config_path, "rb") as f:
        config = tomllib.load(f)

    # Expand environment variables i.e. %appdata%
    config["database"]["path"] = os.path.expandvars(config["database"].get("path"))
    config["config"]["path"] = os.path.expandvars(config["config"].get("path"))

    current_config_path = Path(config["config"]["path"])

    # Check if the current config path in the base config is different from the template one, if so, load that instead
    if current_config_path != config_path:
        with open(current_config_path, "rb") as f:
            config = tomllib.load(f)

    config["database"]["path"] = os.path.expandvars(config["database"].get("path"))
    config["config"]["path"] = os.path.expandvars(config["config"].get("path"))

    return config

def set_config_path(config, config_path: Path):
    config["config"]["path"] = config_path

    data = (files("fott") / "config.toml").read_text()
    template_config = tomllib.loads(data)
    base_config_path = Path(os.path.expandvars(template_config["config"]["path"]))

    base_config_path.write_text(tomli_w.dumps(config), encoding="utf-8")

    success(f"Config path set to {config_path}")

def file_header(index: int, total: int, src_file: Path):
    console.print()
    console.print(f"[cyan]\\[{index}/{total}][/] [bold]{src_file.name}[/]")

class SkipFile(Exception):
    """Raised to skip the current file with a reason, without counting it as a failure."""
    def __init__(self, reason: str, result_key: str):
        super().__init__(reason)
        self.result_key = result_key

def run_batch(video_files: list[Path], process) -> Counter:
    """Run process(src_file, index, total) -> result key for each file, so one bad file doesn't stop the batch."""
    results = Counter()
    for index, src_file in enumerate(video_files, start=1):
        file_header(index, len(video_files), src_file)
        try:
            results[process(src_file, index, len(video_files))] += 1
        except SkipFile as e:
            warn(str(e))
            results[e.result_key] += 1
        except subprocess.CalledProcessError as e:
            tool = Path(str(e.cmd[0])).stem
            detail = (e.stderr or "").replace(str(src_file.absolute()), src_file.name).strip().splitlines()
            error(f"{tool} failed (exit code {e.returncode})" + (f": {detail[-1]}" if detail else ""))
            results["failed"] += 1
        except (OSError, ValueError, KeyError) as e:
            error(f"{type(e).__name__}: {e}")
            results["failed"] += 1
        except (KeyboardInterrupt, EOFError):
            console.print()
            warn("Cancelled")
            results["cancelled"] += 1
            break
    return results

def scan_directory(dbcon, video_files: list[Path]) -> Counter:
    def process(src_file: Path, index: int, total: int) -> str:
        if previously_converted(dbcon, src_file):
            return "skipped"

        streams = ffprobe_to_json(src_file).get("streams", [])
        if any(s.get("tags", {}).get("title") == STREAM_TITLE for s in streams):
            mark_done(dbcon, src_file)
            success("Converted stream found, added to database")
            return "added"
        info("No converted stream found")
        return "not_found"

    return run_batch(video_files, process)

def convert_directory(dbcon, video_files: list[Path], args: argparse.Namespace) -> Counter:
    def process(src_file: Path, index: int, total: int) -> str:
        if not args.force and previously_converted(dbcon, src_file):
            return "skipped"

        full_path = src_file.absolute()
        probe = ffprobe_to_json(full_path)
        target_stream = check_for_candidates(probe)

        output_file = src_file.with_name(src_file.stem + "_converted.mkv")
        info(f"Converting audio stream #{target_stream} to stereo")

        stream_count = len(probe["streams"])
        duration = float(probe.get("format", {}).get("duration") or 0) or None
        try:
            with conversion_progress(index, total, duration) as on_progress:
                convert_to_stereo(full_path, target_stream, stream_count, STREAM_TITLE, output_file, args.dry, on_progress)
        except BaseException:
            # Don't leave a half-written file behind on failure or Ctrl+C
            try:
                output_file.unlink(missing_ok=True)
            except OSError:
                pass
            raise

        if args.dry:
            success("Dry run passed [dim](no file created, original left in place)[/]")
            return "dry_run"

        archive_file(src_file)
        output_file = output_file.rename(src_file.with_name(src_file.stem + ".mkv"))
        mark_done(dbcon, output_file, src_file)
        success(f"Done: {output_file.name}")
        return "converted"

    return run_batch(video_files, process)

@contextmanager
def conversion_progress(index: int, total: int, duration: float | None):
    """Show a bar for the current file and one for the whole batch; yields a callback taking seconds processed."""
    progress = Progress(
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        TimeRemainingColumn(compact=True),
        TextColumn("[dim]{task.fields[speed]}[/]"),
        console=console,
        transient=True,
    )
    file_task = progress.add_task("  This file", total=duration, speed="")
    overall_task = progress.add_task("  Overall  ", total=total, completed=index - 1, speed=f"{index}/{total}")

    def on_progress(seconds: float, speed: str):
        progress.update(file_task, completed=seconds, speed=speed)
        if duration:
            progress.update(overall_task, completed=index - 1 + min(seconds / duration, 1))

    with progress:
        yield on_progress

def convert_to_stereo(input: Path, target_stream: int, target_output_stream: int, stream_title: str, output: Path, dry_run: bool = False, on_progress=None):
    if not dry_run:
        cmd = [
            "ffmpeg",
            "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-nostats", "-progress", "pipe:1",

            "-i", input,

            "-map", "0",
            "-map", "-0:t",
            "-map", f"0:a:{target_stream}",

            "-c", "copy",

            f"-filter:a:{target_output_stream}", "pan=stereo|FL=1.2*FC+0.7*FL+0.7*BL|FR=1.2*FC+0.7*FR+0.7*BR",
            f"-c:a:{target_output_stream}", "aac",
            f"-b:a:{target_output_stream}", "192k",

            f"-metadata:s:a:{target_output_stream}", f"title={stream_title}",
            output
        ]
    else:
        cmd = [
            "ffmpeg",
            "-hide_banner", "-loglevel", "error", "-nostdin",
            "-nostats", "-progress", "pipe:1",
            "-i", input,

            "-map", "0",
            "-map", "-0:t",
            "-map", f"0:a:{target_stream}",

            "-c", "copy",
            "-f", "null", "-"
        ]

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")

    # Drain stderr on a thread so a chatty ffmpeg can't block on a full pipe
    stderr_lines = []
    stderr_reader = threading.Thread(target=lambda: stderr_lines.extend(proc.stderr), daemon=True)
    stderr_reader.start()

    try:
        # -progress writes key=value lines; out_time_us is how far into the file ffmpeg is
        speed = ""
        for line in proc.stdout:
            key, _, value = line.strip().partition("=")
            if key == "speed":
                speed = value if value != "N/A" else ""
            elif key in ("out_time_us", "out_time_ms") and value.isdigit() and on_progress:
                on_progress(int(value) / 1_000_000, speed)
        proc.wait()
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    finally:
        stderr_reader.join(timeout=5)

    if proc.returncode != 0:
        # Windows reports negative exit codes as unsigned 32-bit values
        returncode = proc.returncode - 2**32 if proc.returncode >= 2**31 else proc.returncode
        raise subprocess.CalledProcessError(returncode, cmd, stderr="".join(stderr_lines))

def archive_file(src_file_path: Path):
    archive_folder = src_file_path.parent / ARCHIVE_FOLDER_NAME
    archive_folder.mkdir(parents=True, exist_ok=True)

    dst = archive_folder / src_file_path.name
    shutil.move(src_file_path, dst)
    console.print(f"[dim]  Original moved to {ARCHIVE_FOLDER_NAME}/{src_file_path.name}[/]")

def ffprobe_to_json(file_path: Path):
    cmd = [
            "ffprobe",
            "-v", "error",
            "-show_streams",
            "-show_format",
            "-select_streams", "a",
            "-print_format", "json",
            file_path
        ]
    p = subprocess.run(cmd, capture_output=True, text=True, check=True, encoding="utf-8")
    return json.loads(p.stdout)

def check_for_candidates(stream_info):
    streams = stream_info["streams"]

    candidates = []
    for audio_index, s in enumerate(streams):
        if (s.get("channels") or 0) < 6:
            continue
        tags = s.get("tags", {})
        candidates.append({
            "index": audio_index,
            "title": tags.get("title", "-"),
            "lang": tags.get("language", "-"),
            "codec": s.get("codec_name", "-"),
            "channels": s.get("channel_layout") or str(s.get("channels")),
        })

    if not candidates:
        raise SkipFile("No 5.1 audio stream found, skipping", "no_surround")
    if len(candidates) == 1:
        return candidates[0]["index"]

    table = Table(title="Multiple 5.1 streams found", title_justify="left", title_style="bold")
    table.add_column("#", style="cyan", justify="right")
    table.add_column("Title")
    table.add_column("Language")
    table.add_column("Codec", style="dim")
    table.add_column("Channels", style="dim")
    for c in candidates:
        table.add_row(str(c["index"]), c["title"], c["lang"], c["codec"], c["channels"])
    console.print(table)

    valid_options = [str(c["index"]) for c in candidates]
    return IntPrompt.ask("Select stream", console=console, choices=valid_options, default=int(valid_options[0]))

def init_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(db_path)
    cursor = connection.cursor()
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS fott (
        id INTEGER PRIMARY KEY,
        src_path TEXT,
        out_path TEXT,
        out_size INTEGER,
        out_mtime_ns INTEGER,
        converted_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (out_path, out_size, out_mtime_ns)
    );
    """)
    connection.commit()
    return connection

def previously_converted(dbcon, out_path: Path) -> bool:
    stats = out_path.stat()
    params = (str(out_path), stats.st_size, stats.st_mtime_ns)
    res = dbcon.execute( "SELECT converted_at FROM fott WHERE out_path=? AND out_size=? AND out_mtime_ns=?", params )
    row = res.fetchone()

    if row:
        warn(f"Already converted on {row[0]}, skipping [dim](use -f to convert again)[/]")
        return True

    return False

def mark_done(dbcon,  out_path: Path, src_path: Path = None):
    stats = out_path.stat()
    dbcon.execute(
        "INSERT OR REPLACE INTO fott (src_path, out_path, out_size, out_mtime_ns) VALUES (?, ?, ?, ?)",
        (str(src_path), str(out_path), stats.st_size, stats.st_mtime_ns)
    )
    dbcon.commit()

def init_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="fott")
    parser.add_argument("target_dir", help="Target directory or file, defaults to current", type=str, default="", nargs="?")
    parser.add_argument("-d", "--dry", help="Perform a dry run", action="store_true", default=False)
    parser.add_argument("-s", "--scan", help="Scan directory for previously converted files and add them to the database", action="store_true", default=False)
    parser.add_argument("-f", "--force", help="Overwrite existing conversions", action="store_true", default=False)
    parser.add_argument("-v", "--verbose", help="Show extra startup details", action="store_true", default=False)
    parser.add_argument("--auto-delete", help="Auto delete original file after conversion", action="store_true", default=False)
    parser.add_argument("--config", help="Display current config and path", action="store_true", default=False)
    parser.add_argument("--set-config", help="Set config path", type=str, default=None)

    return parser.parse_args()

if __name__ == "__main__":
    raise SystemExit(main())

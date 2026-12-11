# FOtT - *F*ive *O*ne *t*o *T*wo

An automation tool that makes dialog clearer when converting 5.1 surround audio into stereo, by boosting the center channel (where dialogue usually lives) while keeping the rest of the mix balanced.
## What it does

### Input: a typical 5.1 stream


                [ FC ]
             Center (dialog)

        [ FL ]         [ FR ]
      Front Left     Front Right


        [ SL ]         [ SR ]
     Surround L      Surround R

                [ SUB ]
                Subwoofer

### Downmix strategy (5.1 → 2.0)

#### Left output

    FC ──(×1.2)─────────┐
                        ├──► LEFT OUT [L]
    FL ──(×0.7)─────────┤
                        │
    SL ──(×0.7)─────────┘


    
 #### Right output

    FC ──(×1.2)─────────┐
                        ├──► RIGHT OUT [R]
    FR ──(×0.7)─────────┤
                        │
    SR ──(×0.7)─────────┘

## Result
- Dialog is more prominent (boosted center channel)
- Less “volume riding” during high dynamic range scenes (action/music vs. speech)
- Still sounds like the original mix, just with clearer speech

## Requirements
 - [Python](https://www.python.org/downloads/)
   - 3.12 or later
 - [ffmpeg](https://www.ffmpeg.org/download.html)
   - Windows: `winget install -e --id Gyan.FFmpeg`

# Installation
```
pip install git+https://github.com/archead/fott
```

## Usage
- run `fott` in any directory with video files, or pass a directory or a single file
- only `.mkv` and `.mp4` files are picked up; everything else is ignored
- originals are moved to a `fott_archive` folder next to the converted file
```
usage: fott [-h] [-d] [-s] [-f] [-v] [--auto-delete] [--config]
            [--set-config SET_CONFIG]
            [target_dir]

positional arguments:
  target_dir            Target directory or file, defaults to current

options:
  -h, --help            show this help message and exit
  -d, --dry             Perform a dry run
  -s, --scan            Scan directory for previously converted files and add
                        them to the database
  -f, --force           Overwrite existing conversions
  -v, --verbose         Show extra startup details
  --auto-delete         Auto delete original file after conversion
  --config              Display current config and path
  --set-config SET_CONFIG
                        Set config path
```

### Example output
```
────────────────────────── fott · Converting 4 files ──────────────────────────

[1/4] movie.mkv
Multiple 5.1 streams found
┌───┬─────────────┬──────────┬───────┬───────────┐
│ # │ Title       │ Language │ Codec │ Channels  │
├───┼─────────────┼──────────┼───────┼───────────┤
│ 0 │ English 5.1 │ eng      │ ac3   │ 5.1(side) │
│ 1 │ Commentary  │ eng      │ ac3   │ 5.1(side) │
└───┴─────────────┴──────────┴───────┴───────────┘
Select stream [0/1] (0): 0
• Converting audio stream #0 to stereo
  This file ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━  62% 00:41 38.2x
  Overall   ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━  15% 04:10 1/4
```
When multiple 5.1 streams exist you're asked to pick one (press Enter for the first).
Progress bars clear as each file finishes, and a summary is printed at the end:
```
  Original moved to fott_archive/movie.mkv
✔ Done: movie.mkv

[2/4] show_s01e01.mkv
! Already converted on 2026-12-11 22:14:51, skipping (use -f to convert again)

[3/4] trailer.mp4
! No 5.1 audio stream found, skipping

[4/4] broken.mkv
✖ ffprobe failed (exit code 1): broken.mkv: Invalid data found when processing input

───────────────────────────────────────────────────────────────────────────────
1 converted  ·  1 skipped (already done)  ·  1 no 5.1 audio  ·  1 failed  (3m 12s)
```
- A file that fails doesn't stop the batch, and any half-written output is cleaned up
- Press `Ctrl+C` to cancel; the summary is still printed
- Exit code is `0` on success, `1` if any file failed, `130` if cancelled

## Building
This project uses [Poetry](https://python-poetry.org/) for a build system
You can build it locally via:
```
poetry build
```



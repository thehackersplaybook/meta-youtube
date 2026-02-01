import argparse
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional, Sequence, Union
import sys
import re
import unicodedata
from pathlib import Path


def get_youtube_video_arg() -> argparse.Namespace:
    """
    Get the YouTube video URL and output folder from command line arguments.
    """
    parser = argparse.ArgumentParser(description="Download YouTube videos using yt-dlp")
    parser.add_argument(
        "--youtube-video",
        "--youtube-video-url",
        dest="youtube_video_url",
        type=str,
        required=True,
        help="YouTube video URL to download",
    )
    parser.add_argument(
        "--output-folder",
        dest="output_folder",
        type=str,
        default="downloads/youtube",
        help="Output folder for downloaded videos (default: downloads/youtube)",
    )
    parser.add_argument(
        "--format",
        dest="format_selector",
        type=str,
        default="bv*+ba/b",
        help="yt-dlp format selector (default: bv*+ba/b, try 'best' for compatibility)",
    )
    args = parser.parse_args()
    return args


def download_youtube_with_ytdlp_mac(
    url: str,
    output: Union[str, Path],
    *,
    format_selector: str = "bv*+ba/b",
    extra_args: Optional[Sequence[str]] = None,
    ensure_ffmpeg: bool = True,
    update_if_present: bool = False,
) -> Path:
    """
    Download a YouTube URL using yt-dlp on macOS.
    - If yt-dlp isn't found, installs it via Homebrew.
    - Optionally ensures ffmpeg is installed (needed for merging best video+audio).
    - Self-contained (no Python deps), assumes macOS + brew usage.

    Parameters
    ----------
    url : str
        YouTube video (or playlist) URL.
    output : str | Path
        Output path:
          - If it's a directory, yt-dlp will use its default filename template inside it.
          - If it has an extension or looks like a filename, it will be used as -o template.
            Example: "/tmp/%(title)s.%(ext)s" or "/tmp/video.%(ext)s"
    format_selector : str
        yt-dlp -f selector. Default downloads best video+audio, fallback best.
    extra_args : Sequence[str] | None
        Extra yt-dlp args (e.g. ["--no-playlist"], ["--write-subs", "--sub-lang", "en"]).
    ensure_ffmpeg : bool
        If True, installs ffmpeg via brew if not found.
    update_if_present : bool
        If True, runs `brew upgrade yt-dlp` when yt-dlp is already installed.

    Returns
    -------
    Path
        The output directory (if output is a directory) or the resolved output template path.

    Notes
    -----
    Downloading YouTube videos may violate YouTube's Terms of Service unless you have
    permission / rights for the content. Use responsibly.
    """

    def _run(cmd: Sequence[str], *, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(cmd, check=check, text=True, capture_output=True)

    def _brew_install(pkg: str) -> None:
        brew = shutil.which("brew")
        if not brew:
            raise RuntimeError(
                "Homebrew ('brew') not found. Install Homebrew first, then retry.\n"
                "Tip: https://brew.sh"
            )
        try:
            # Keep Homebrew output minimal but not silent (helps debugging)
            _run([brew, "install", pkg], check=True)
        except subprocess.CalledProcessError as e:
            raise RuntimeError(
                f"Failed to install {pkg} with Homebrew.\n"
                f"STDOUT:\n{e.stdout}\n\nSTDERR:\n{e.stderr}"
            ) from e

    def _brew_upgrade(pkg: str) -> None:
        brew = shutil.which("brew")
        if not brew:
            return
        try:
            _run([brew, "upgrade", pkg], check=False)
        except Exception:
            # Non-fatal if upgrade fails; install path still works.
            pass

    # Guard: macOS only
    if os.uname().sysname != "Darwin":
        raise OSError("This helper is intended for macOS (Darwin) only.")

    # Ensure yt-dlp
    ytdlp = shutil.which("yt-dlp")
    if ytdlp:
        if update_if_present:
            _brew_upgrade("yt-dlp")
    else:
        _brew_install("yt-dlp")
        ytdlp = shutil.which("yt-dlp")
        if not ytdlp:
            raise RuntimeError(
                "yt-dlp install appeared to succeed, but 'yt-dlp' is still not on PATH."
            )

    # Ensure ffmpeg (optional but recommended for bestvideo+bestaudio merges)
    if ensure_ffmpeg and not shutil.which("ffmpeg"):
        _brew_install("ffmpeg")
        if not shutil.which("ffmpeg"):
            raise RuntimeError(
                "ffmpeg install appeared to succeed, but 'ffmpeg' is still not on PATH."
            )

    out = Path(output).expanduser().resolve()
    out_is_dir = out.exists() and out.is_dir()

    # If output is an existing dir, we let yt-dlp use its default filename template inside it.
    # Otherwise, treat output as an -o template (string).
    args = [ytdlp, "-f", format_selector]

    if extra_args:
        args.extend(list(extra_args))

    if out_is_dir:
        args.extend(["-P", str(out)])
    else:
        # If user passed a directory path that doesn't exist, create it and use -P
        # Only if it looks like a directory (no suffix) and ends with "/"
        # Otherwise use -o
        if str(output).endswith("/") or (
            out.suffix == "" and str(output).endswith(os.sep)
        ):
            out.mkdir(parents=True, exist_ok=True)
            args.extend(["-P", str(out)])
        else:
            # Ensure parent dir exists if user provided a filename/template
            out.parent.mkdir(parents=True, exist_ok=True)
            args.extend(["-o", str(out)])

    args.append(url)

    try:
        _run(args, check=True)
    except subprocess.CalledProcessError as e:
        raise RuntimeError(
            "yt-dlp failed.\n"
            f"Command: {' '.join(args)}\n\n"
            f"STDOUT:\n{e.stdout}\n\nSTDERR:\n{e.stderr}"
        ) from e

    return out if out_is_dir else out


def download_youtube_with_ytdlp(
    url: str,
    output: Union[str, Path],
    *,
    format_selector: str = "bv*+ba/b",
    extra_args: Optional[Sequence[str]] = None,
    ensure_ffmpeg: bool = True,
    update_if_present: bool = False,
    cookies_from_browser: Optional[str] = None,  # e.g. "chrome"
) -> Path:
    """
    macOS + Windows wrapper, plus SABR/403 workarounds:
    - Try youtube:player_client=android (often fixes SABR forcing).
    - Optional cookies from browser (most reliable for 403).
    - Returns the FINAL downloaded file path, renamed to underscore_case.
    """

    def _run(cmd: Sequence[str], *, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(
            cmd, check=check, text=True, capture_output=True, shell=False
        )

    def _is_macos() -> bool:
        return sys.platform == "darwin"

    def _is_windows() -> bool:
        return os.name == "nt"

    def _cmd_exists(name: str) -> bool:
        return shutil.which(name) is not None

    # --- your existing _ensure_tool logic can stay as-is ---
    # Ensure yt-dlp (keep your installer logic)
    ytdlp_path = shutil.which("yt-dlp")
    if not ytdlp_path:
        # If you want auto-install, call your existing _ensure_tool here.
        raise RuntimeError("yt-dlp not found on PATH")

    # Ensure ffmpeg if requested
    if ensure_ffmpeg and not _cmd_exists("ffmpeg"):
        # If you want auto-install, call your existing _ensure_tool here.
        raise RuntimeError("ffmpeg not found on PATH (needed for merge)")

    out = Path(output).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)

    # Use a predictable template and force filesystem-safe names.
    # We'll still post-rename to strict underscore_case lowercase.
    base = [
        ytdlp_path,
        "-P",
        str(out),
        "-o",
        "%(title)s [%(id)s].%(ext)s",
        "--restrict-filenames",
        "--print",
        "after_move:filepath",
        "-f",
        format_selector,
    ]

    if extra_args:
        base.extend(list(extra_args))

    if cookies_from_browser:
        base += ["--cookies-from-browser", cookies_from_browser]

    # Attempt order: android -> ios -> web
    attempts = [
        base + ["--extractor-args", "youtube:player_client=android", url],
        base + ["--extractor-args", "youtube:player_client=ios", url],
        base + ["--extractor-args", "youtube:player_client=web", url],
    ]

    last_err = None
    for cmd in attempts:
        try:
            res = _run(cmd, check=True)
            # final line should be filepath
            downloaded_path = (
                Path(res.stdout.strip().splitlines()[-1]).expanduser().resolve()
            )

            final_path = to_underscore_case_filename(downloaded_path)
            if final_path != downloaded_path:
                downloaded_path.rename(final_path)

            return final_path

        except subprocess.CalledProcessError as e:
            last_err = (
                "yt-dlp failed.\n"
                f"Command: {' '.join(map(str, cmd))}\n\n"
                f"STDOUT:\n{e.stdout}\n\nSTDERR:\n{e.stderr}"
            )

    raise RuntimeError(last_err or "yt-dlp failed for unknown reasons.")


def download_youtube_video_in_folder(
    youtube_video_url: str,
    output_folder: Union[str, Path],
    format_selector: str = "bv*+ba/b",
) -> Path:
    """
    Download a YouTube video into a folder.
    """
    # create output folder if it doesn't exist
    if not isinstance(output_folder, Path):
        output_folder = Path(output_folder)

    if not output_folder.exists():
        output_folder.mkdir(parents=True, exist_ok=True)

    # download video
    return download_youtube_with_ytdlp(
        url=youtube_video_url,
        output=output_folder,
        format_selector=format_selector,
    )


def to_underscore_case_filename(path: str | Path) -> Path:
    p = Path(path)
    name = p.stem
    ext = p.suffix.lower()

    name = unicodedata.normalize("NFKD", name)
    name = name.encode("ascii", "ignore").decode("ascii")

    name = re.sub(r"[^\w]+", "_", name)
    name = re.sub(r"_+", "_", name).strip("_")

    return p.with_name(f"{name.lower()}{ext}")


def convert_video_to_mp3(
    video_path: Union[str, Path],
    output_mp3: Union[str, Path] | None = None,
    *,
    bitrate: str = "192k",
    overwrite: bool = True,
) -> Path:
    """
    Convert a video file to MP3 using ffmpeg.
    Automatically installs ffmpeg if missing (macOS + Windows).

    Parameters
    ----------
    video_path : str | Path
        Path to input video file.
    output_mp3 : str | Path | None
        Path to output mp3 file. If None, uses same name with .mp3.
    bitrate : str
        MP3 bitrate (e.g. "128k", "192k", "320k").
    overwrite : bool
        Overwrite output file if it exists.

    Returns
    -------
    Path
        Path to the generated MP3 file.
    """

    def run(cmd, check=True):
        return subprocess.run(cmd, check=check, text=True, capture_output=True)

    def is_macos() -> bool:
        return sys.platform == "darwin"

    def is_windows() -> bool:
        return os.name == "nt"

    def ensure_ffmpeg():
        if shutil.which("ffmpeg"):
            return

        if is_macos():
            brew = shutil.which("brew")
            if not brew:
                raise RuntimeError("ffmpeg not found and Homebrew is not installed.")
            run([brew, "install", "ffmpeg"])

        elif is_windows():
            winget = shutil.which("winget")
            choco = shutil.which("choco")

            if winget:
                run(
                    [
                        winget,
                        "install",
                        "--id",
                        "Gyan.FFmpeg",
                        "--silent",
                        "--accept-source-agreements",
                        "--accept-package-agreements",
                    ]
                )
            elif choco:
                run(["choco", "install", "ffmpeg", "-y"])
            else:
                raise RuntimeError(
                    "ffmpeg not found and neither winget nor chocolatey is available."
                )

        else:
            raise OSError("Unsupported OS. Only macOS and Windows are supported.")

        if not shutil.which("ffmpeg"):
            raise RuntimeError("ffmpeg install failed or is not on PATH.")

    # ---------- validation ----------
    video = Path(video_path).expanduser().resolve()
    if not video.exists():
        raise FileNotFoundError(video)

    if output_mp3 is None:
        output = video.with_suffix(".mp3")
    else:
        output = Path(output_mp3).expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)

    ensure_ffmpeg()

    cmd = [
        "ffmpeg",
        "-i",
        str(video),
        "-vn",  # no video
        "-acodec",
        "libmp3lame",
        "-ab",
        bitrate,
    ]

    if overwrite:
        cmd.append("-y")
    else:
        cmd.append("-n")

    cmd.append(str(output))

    try:
        run(cmd, check=True)
    except subprocess.CalledProcessError as e:
        raise RuntimeError(
            "ffmpeg conversion failed.\n" f"STDOUT:\n{e.stdout}\n\nSTDERR:\n{e.stderr}"
        ) from e

    return output


if __name__ == "__main__":
    print("Downloading YouTube video...")
    args = get_youtube_video_arg()
    print(f"YouTube video URL: {args.youtube_video_url}")
    print(f"Output folder: {args.output_folder}")

    try:
        download_youtube_video_in_folder(
            youtube_video_url=args.youtube_video_url,
            output_folder=args.output_folder,
        )
        print("YouTube video downloaded successfully!")
    except RuntimeError as e:
        print(f"Error downloading video: {e}")
        print("\nTroubleshooting tips:")
        print("1. Make sure the YouTube URL is valid and accessible")
        print("2. Try updating yt-dlp: brew upgrade yt-dlp")
        print("3. Some videos may be restricted or require different format options")
        print(
            "4. Try using a different format selector (e.g., 'best' instead of 'bv*+ba/b')"
        )
        sys.exit(1)
    except Exception as e:
        print(f"Unexpected error: {e}")
        sys.exit(1)

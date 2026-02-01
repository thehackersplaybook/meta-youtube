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
) -> Path:
    """
    Download a YouTube URL using yt-dlp on macOS or Windows.

    Behavior
    --------
    - macOS: installs yt-dlp (and optionally ffmpeg) via Homebrew if missing.
    - Windows: installs yt-dlp (and optionally ffmpeg) via winget if available,
      else Chocolatey if available. (No interactive prompts.)
    - Uses only stdlib; self-contained wrapper.

    Parameters
    ----------
    url : str
        YouTube video/playlist URL.
    output : str | Path
        Output path:
          - If it's an existing directory => download into it.
          - Otherwise treated as yt-dlp output template via -o.
            Example: "C:\\Users\\Adi\\Downloads\\%(title)s.%(ext)s"
    format_selector : str
        yt-dlp -f selector. Default: best video+audio, fallback best.
    extra_args : Sequence[str] | None
        Extra yt-dlp args, e.g. ["--no-playlist"].
    ensure_ffmpeg : bool
        If True, ensure ffmpeg is installed (needed for merging best video+audio).
    update_if_present : bool
        If True:
          - macOS: runs `brew upgrade yt-dlp`
          - Windows: attempts `winget upgrade yt-dlp` or `choco upgrade yt-dlp`

    Returns
    -------
    Path
        The resolved output directory (if output is an existing dir) or the resolved
        output template path.

    Notes
    -----
    Downloading YouTube videos may violate YouTube's Terms of Service unless you have
    permission / rights for the content. Use responsibly.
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

    def _raise_install_help(tool_name: str, details: str) -> None:
        raise RuntimeError(
            f"Could not install {tool_name} automatically.\n"
            f"{details}\n\n"
            "Install it manually and ensure it's on PATH, then retry."
        )

    # -------- macOS installers (brew) --------
    def _brew_install(pkg: str) -> None:
        brew = shutil.which("brew")
        if not brew:
            _raise_install_help(
                pkg, "Homebrew ('brew') not found. Install from https://brew.sh"
            )
        try:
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
            pass

    # -------- Windows installers (winget/choco) --------
    def _winget_install(pkg_id: str) -> bool:
        """
        Installs by winget id. Returns True if attempted and succeeded.
        """
        winget = shutil.which("winget")
        if not winget:
            return False

        # Accept source/package agreements, machine-wide if possible
        cmd = [
            winget,
            "install",
            "--id",
            pkg_id,
            "--silent",
            "--accept-source-agreements",
            "--accept-package-agreements",
        ]
        try:
            _run(cmd, check=True)
            return True
        except subprocess.CalledProcessError:
            return False

    def _winget_upgrade(pkg_id: str) -> None:
        winget = shutil.which("winget")
        if not winget:
            return
        try:
            _run(
                [
                    winget,
                    "upgrade",
                    "--id",
                    pkg_id,
                    "--silent",
                    "--accept-source-agreements",
                    "--accept-package-agreements",
                ],
                check=False,
            )
        except Exception:
            pass

    def _choco_install(pkg: str) -> bool:
        choco = shutil.which("choco")
        if not choco:
            return False
        try:
            _run([choco, "install", pkg, "-y"], check=True)
            return True
        except subprocess.CalledProcessError:
            return False

    def _choco_upgrade(pkg: str) -> None:
        choco = shutil.which("choco")
        if not choco:
            return
        try:
            _run([choco, "upgrade", pkg, "-y"], check=False)
        except Exception:
            pass

    def _ensure_tool(
        tool: str, *, mac_pkg: str, win_winget_id: str, win_choco_pkg: str
    ) -> str:
        """
        Ensure tool exists, install if missing. Returns resolved executable path.
        """
        exe = shutil.which(tool)
        if exe:
            return exe

        if _is_macos():
            _brew_install(mac_pkg)
        elif _is_windows():
            ok = _winget_install(win_winget_id)
            if not ok:
                ok = _choco_install(win_choco_pkg)
            if not ok:
                _raise_install_help(
                    tool,
                    "Neither winget nor Chocolatey could install it (or they are missing). "
                    "Try installing winget (App Installer) or Chocolatey.",
                )
        else:
            _raise_install_help(
                tool,
                "Unsupported OS for auto-install. Only macOS and Windows are supported.",
            )

        exe = shutil.which(tool)
        if not exe:
            _raise_install_help(
                tool, f"Install seemed to succeed, but '{tool}' is still not on PATH."
            )
        return exe

    # -------- OS guard --------
    if not (_is_macos() or _is_windows()):
        raise OSError("This helper supports only macOS and Windows.")

    # -------- ensure yt-dlp --------
    ytdlp_path = shutil.which("yt-dlp")
    if ytdlp_path:
        if update_if_present:
            if _is_macos():
                _brew_upgrade("yt-dlp")
            else:
                _winget_upgrade("yt-dlp.yt-dlp")  # winget id
                _choco_upgrade("yt-dlp")
    else:
        ytdlp_path = _ensure_tool(
            "yt-dlp",
            mac_pkg="yt-dlp",
            win_winget_id="yt-dlp.yt-dlp",
            win_choco_pkg="yt-dlp",
        )

    # -------- ensure ffmpeg (optional) --------
    if ensure_ffmpeg and not _cmd_exists("ffmpeg"):
        _ensure_tool(
            "ffmpeg",
            mac_pkg="ffmpeg",
            win_winget_id="Gyan.FFmpeg",
            win_choco_pkg="ffmpeg",
        )

    # -------- output handling --------
    out = Path(output).expanduser().resolve()

    args = [ytdlp_path, "-f", format_selector]
    if extra_args:
        args.extend(list(extra_args))

    if out.exists() and out.is_dir():
        # Download into dir (keep yt-dlp default file naming)
        args.extend(["-P", str(out)])
        returned = out
    else:
        # Treat as -o template/filename
        out.parent.mkdir(parents=True, exist_ok=True)
        args.extend(["-o", str(out)])
        returned = out

    args.append(url)

    ## rename output file to underscore_case
    returned = to_underscore_case_filename(returned)
    returned = str(returned)

    try:
        _run(args, check=True)
    except subprocess.CalledProcessError as e:
        raise RuntimeError(
            "yt-dlp failed.\n"
            f"Command: {' '.join(map(str, args))}\n\n"
            f"STDOUT:\n{e.stdout}\n\nSTDERR:\n{e.stderr}"
        ) from e

    return returned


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
    """
    Convert a file path to lowercase underscore_case.
    - Normalizes unicode
    - Removes quotes and special punctuation
    - Replaces spaces and separators with underscores
    - Collapses multiple underscores
    - Preserves extension
    """

    p = Path(path)
    name = p.stem
    ext = p.suffix.lower()

    # Normalize unicode (handles weird quotes like ＂)
    name = unicodedata.normalize("NFKD", name)
    name = name.encode("ascii", "ignore").decode("ascii")

    # Replace separators with underscores
    name = re.sub(r"[^\w]+", "_", name)

    # Remove leading/trailing underscores and collapse multiples
    name = re.sub(r"_+", "_", name).strip("_")

    return Path(f"{name.lower()}{ext}")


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

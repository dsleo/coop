"""OS-level containment for the agent (macOS `sandbox-exec`).

Blocks reading the home directory (except what the agent CLIs need) and writing anywhere except the worktree, temp dirs and the
agent CLIs' own config/cache dirs. Linux has no equivalent here: tool restrictions only.
"""

from __future__ import annotations

import re
import shutil
import sys
import tempfile
from pathlib import Path

SECRET_DIRS = [
    ".ssh", ".aws", ".gnupg", ".config/gh", ".config/gcloud", ".azure", ".kube", ".docker", ".netrc", ".npmrc",
    ".claude/projects", ".claude/history.jsonl", ".claude/CLAUDE.md",  # other sessions' transcripts and the helper's global instructions
    ".cache/huggingface", ".huggingface", ".cargo/credentials", ".cargo/credentials.toml",
]
WRITABLE_HOME = [".claude", ".codex", ".gemini", ".cache", ".local", ".npm", "Library/Caches", "Library/Logs"]
WRITABLE_HOME_REGEX = [r"\.claude\.json.*", r"\.gemini.*", r"\.codex.*"]
# Home is unreadable except for what the agent CLIs and their runtimes need to start and authenticate.
READABLE_HOME = [
    *WRITABLE_HOME, ".config/claude", ".config/git", ".gitconfig", ".nvm", ".volta", ".fnm", ".bun", ".deno", ".cargo", ".rustup",
    ".pyenv", ".asdf", ".rbenv", ".sdkman", ".nodenv", "Library/Keychains", "Library/Preferences", "Library/Application Support/Claude",
    "Library/Application Support/com.anthropic.claudefordesktop",
]
# Inside the writable CLI dirs, what would let a run change the helper's own agent behaviour afterwards.
PROTECTED_HOME = [
    ".claude/settings.json", ".claude/settings.local.json", ".claude/CLAUDE.md", ".claude/hooks", ".claude/commands", ".claude/agents",
    ".claude/skills", ".claude/plugins", ".claude/keybindings.json", ".codex/config.toml", ".codex/AGENTS.md", ".codex/hooks",
    ".gemini/settings.json", ".gemini/GEMINI.md", ".gemini/extensions", ".local/bin",
    ".claude/projects", ".claude.json", ".local/share/uv", ".npm/_npx",  # later sessions read these; coop's own code; npx cache used by MCP servers
]


def available() -> bool:
    return sys.platform == "darwin" and shutil.which("sandbox-exec") is not None


def profile(workdir: Path, home: Path | None = None) -> str:
    home = (home or Path.home()).resolve()
    tmp = Path(tempfile.gettempdir()).resolve()
    quote = lambda p: '"' + str(p).replace("\\", "\\\\").replace('"', '\\"') + '"'
    deny_read = " ".join(f"(subpath {quote(home / d)})" for d in SECRET_DIRS)
    writable = [workdir.resolve(), tmp, Path("/dev"), Path("/private/var/folders"), *(home / d for d in WRITABLE_HOME)]
    allow_write = " ".join(f"(subpath {quote(p)})" for p in writable)
    allow_write += " " + " ".join(f'(regex #"^{re.escape(str(home))}/{r}")' for r in WRITABLE_HOME_REGEX)
    allow_read = " ".join(f"(subpath {quote(home / d)})" for d in READABLE_HOME)
    allow_read += " " + " ".join(f'(regex #"^{re.escape(str(home))}/{r}")' for r in WRITABLE_HOME_REGEX)
    protected = " ".join(f"(subpath {quote(home / d)})" for d in PROTECTED_HOME)
    return (
        "(version 1)\n(allow default)\n"
        # contents of anything in home are off limits unless listed (names and stat still work, so toolchains resolve)
        f"(deny file-read-data (subpath {quote(home)}))\n"
        f"(allow file-read-data (literal {quote(home)}) {allow_read})\n"
        f"(deny file-read* {deny_read})\n"
        f"(deny file-write* (require-not (require-any {allow_write})))\n"
        f"(deny file-write* {protected})\n"
    )


def wrap(cmd: list[str], workdir: Path) -> list[str]:
    return ["sandbox-exec", "-p", profile(workdir), *cmd]

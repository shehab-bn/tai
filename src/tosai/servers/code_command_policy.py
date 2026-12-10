"""Code Mode command classification without execution."""

from tosai.core.policy import Risk, Verdict, classify_command
from tosai.servers.code import parts

PROJECT_CHECKS = frozenset({
    ("npm", "test"), ("pytest",), ("go", "test"), ("cargo", "test"),
    ("npm", "run", "build"),
})
GIT_READ = frozenset({"git_status", "git_diff", "git_log"})


def review(tool: str, argv: tuple[str, ...] = ()) -> Verdict:
    """Classify an exact tool request without resolving or running a binary."""
    if tool in GIT_READ and not argv:
        return Verdict(Risk.READ, "Fixed project Git inspection.")
    if tool == "git_commit" and not argv:
        return Verdict(Risk.CHANGE, "Commit requires human approval of the exact staged diff.")
    if tool != "run_command" or not argv or len(argv) > 3:
        return Verdict(Risk.DENIED, "Unsupported project command.")
    if any(not word or len(word) > 512 or any(ord(char) < 32 for char in word)
           for word in argv):
        return Verdict(Risk.DENIED, "Invalid project command argument.")
    baseline = classify_command(" ".join(argv))
    if baseline.risk >= Risk.DESTRUCTIVE:
        return Verdict(Risk.DENIED, baseline.reason)
    if argv in PROJECT_CHECKS:
        return Verdict(Risk.CHANGE, "Executes project code in a disposable sandbox.")
    if argv == ("ls",):
        return Verdict(Risk.READ, "Exact allowlisted project command.")
    if len(argv) == 2 and argv[0] in {"ls", "cat"} and not argv[1].startswith("-"):
        try:
            parts(argv[1])
        except ValueError:
            pass
        else:
            return Verdict(Risk.READ, "Use the guarded project file tools for this path.")
    return Verdict(Risk.DENIED, "Command is outside the project allowlist.")

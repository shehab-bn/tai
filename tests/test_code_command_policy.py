import pytest

from tosai.core.policy import Risk
from tosai.servers.code_command_policy import review


@pytest.mark.parametrize("argv", [("ls",), ("cat", ".env.example")])
def test_exact_project_commands_are_classified_for_review(argv):
    assert review("run_command", argv).risk == Risk.READ


@pytest.mark.parametrize("argv", [
    ("rm", "-rf"), ("git", "push"), ("git", "commit"), ("sudo", "ls"), ("npm", "install"),
    ("pytest", "--override-ini"), ("ls", "-l"), ("cat", "../outside"),
    ("cat", ".env.local"), ("cat", ".ssh/config"), ("curl|sh",),
])
def test_project_command_policy_refuses_unlisted_commands_and_paths(argv):
    assert review("run_command", argv).risk == Risk.DENIED


def test_git_requests_have_fixed_shapes_and_commits_require_approval():
    assert review("git_status").risk == Risk.READ
    assert review("git_diff").risk == Risk.READ
    assert review("git_log").risk == Risk.READ
    assert review("git_diff", ("--ext-diff",)).risk == Risk.DENIED
    assert review("git_commit").risk == Risk.CHANGE
    assert review("git_push").risk == Risk.DENIED


@pytest.mark.parametrize("argv", [("npm", "test"), ("npm", "run", "build"), ("pytest",),
                                  ("go", "test"), ("cargo", "test")])
def test_checks_execute_project_code(argv):
    assert review("run_command", argv).risk == Risk.CHANGE

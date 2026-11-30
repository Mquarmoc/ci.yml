import subprocess

for arguments in (
    ["basedpyright"],
    ["ruff", "check", "--extend-select", "I", "."],
    ["ruff", "format", "--check", "."],
):
    subprocess.run(["uv", "run", "--no-project", *arguments], check=True)

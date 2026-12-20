"""Maintain a single bot-owned tracking issue. Leave review comments untouched."""

import json
import os
import subprocess
import sys
from pathlib import Path

MARKER = "<!-- dota2mind:valve-metadata -->"
TITLE = "[元数据] Valve 数据有变化，待 Linux 验证"


def api(method, path, payload=None):
    command = ["gh", "api", "--method", method, path]
    if payload:
        command.extend(["--input", "-"])
    return json.loads(
        subprocess.check_output(command, input=json.dumps(payload).encode() if payload else None)
    )


def notify(repo, diff, request=api):
    if not diff:
        return
    endpoint = f"repos/{repo}/issues"
    body = f"{MARKER}\n{diff}"
    page = 1
    previous = None
    while True:
        issues = request(
            "GET", endpoint + f"?state=all&creator=github-actions%5Bbot%5D&per_page=100&page={page}"
        )
        for issue in issues:
            if (
                "pull_request" in issue
                or issue["user"]["login"] != "github-actions[bot]"
                or not (issue["body"] or "").startswith(MARKER + "\n")
            ):
                continue
            if issue["state"] == "open":
                if issue["body"] != body:
                    request("PATCH", f"{endpoint}/{issue['number']}", {"body": body})
                return
            if previous is None:
                previous = issue["body"]
        if len(issues) < 100:
            break
        page += 1
    # Respect manual closure of an unchanged report.
    if previous != body:
        request("POST", endpoint, {"title": TITLE, "body": body})


if __name__ == "__main__":
    notify(os.environ["GITHUB_REPOSITORY"], Path(sys.argv[1]).read_text())

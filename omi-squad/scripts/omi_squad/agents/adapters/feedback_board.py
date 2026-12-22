"""Sends one framework issue to the framework workspace's board (`field-feedback add`)."""
from pathlib import Path

from ...shared.adapters.board_client import BoardClient


class FeedbackBoard:
    """`settings` is the project's `field_feedback` section; `project` its workspace folder's name."""

    def __init__(self, settings: dict, project: str):
        self.settings, self.project = settings, project

    def send(self, kind: str, title: str, body: str) -> dict:
        args = ["field-feedback", "add", "--kind", kind, "--title", title, "--body-file", "-"]
        if self.settings.get("project_label", True) is not False:
            args += ["--project", self.project]
        if self.settings.get("redact"):
            args += ["--redact", *self.settings["redact"]]
        return BoardClient(Path(self.settings["workspace"])).call(*args, stdin=body)

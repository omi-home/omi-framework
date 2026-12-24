"""The text the engineer reads when rebasing the task branch on the base conflicts (pure)."""


def conflict_text(key: str, base_branch: str, paths: list[str], log: str) -> str:
    return ("Rebasing your branch on the latest " + base_branch + " conflicts in:\n"
            + "\n".join(f"- {path}" for path in paths)
            + f"\n\nNew commits on {base_branch} since your branch started:\n```\n{log or '(see git log)'}\n```\n\n"
            f"Fetch, rebase task/{key} on origin/{base_branch}, resolve the conflicts and commit.")

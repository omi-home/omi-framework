from ..ports import Ports


def secret_of(p: Ports, name: str) -> str:
    return p.secret_box.open_(p.accounts.sealed_secret(name))

from ..ports import Ports


def for_account(p: Ports, name: str) -> list[str]:
    """The model names the provider of the stored account `name` offers. Run it outside any transaction: the fetch
    waits on the network."""
    account = p.accounts.account_dict(p.accounts.account(name))
    return p.catalog.fetch(account, p.secret_box.open_(p.accounts.sealed_secret(name)))

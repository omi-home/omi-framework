from ..domain.account_rules import blank, clean_models
from ..ports import Ports
from ...shared.domain.errors import BoardError

KEEP = object()   # "leave this field as it is" where None means "clear"


def set_models(p: Ports, name: str, actor: str, add=(), remove=(), fast=KEEP) -> dict:
    row = p.accounts.account(name)
    current = p.accounts.models(row["id"])
    for model in clean_models(remove):
        if model not in current:
            raise BoardError(f"account '{name}' has no model '{model}'")
        p.accounts.remove_model(row["id"], model)
        current.remove(model)
        p.accounts.log_change(actor, name, "model", model, None)
    for model in clean_models(add):
        if model not in current:
            p.accounts.add_model(row["id"], model)
            current.append(model)
            p.accounts.log_change(actor, name, "model", None, model)
    new_fast = row["fast_model"] if fast is KEEP else blank(fast)
    if new_fast is not None and new_fast not in current:
        if fast is KEEP:
            new_fast = None   # its model was removed
        else:
            raise BoardError(f"fast model '{new_fast}' is not in account '{name}' models: {', '.join(current)}")
    if new_fast != row["fast_model"]:
        p.accounts.update_account(row["id"], fast_model=new_fast)
        p.accounts.log_change(actor, name, "fast_model", row["fast_model"], new_fast)
    p.profiles.check_profiles()
    return p.accounts.account_dict(p.accounts.account(name))

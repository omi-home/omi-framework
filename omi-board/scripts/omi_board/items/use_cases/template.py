from ..domain.catalog import KINDS, check_value
from ..ports import Ports


def template(p: Ports, kind):
    check_value("kind", kind, KINDS)
    return p.templates.read(kind)

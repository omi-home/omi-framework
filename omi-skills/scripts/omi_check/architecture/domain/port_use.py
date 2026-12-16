"""port_use: port Protocol methods no use case calls (pure)."""


def unused_methods(methods: list[tuple[int, str, str]],
                   used: set[str]) -> list[tuple[int, str, str]]:
    """Methods of `methods` whose name is not in `used`; `transaction` and dunders are exempt."""
    return [(line, cls, name) for line, cls, name in methods
            if name not in used and name != "transaction"
            and not (name.startswith("__") and name.endswith("__"))]

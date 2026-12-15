from omi_board.entry.wiring import items_ports

def test_items_ports_binds_sqlite():
    import sqlite3
    from omi_board.items.adapters.sqlite_items import SqliteItems
    from omi_board.items.adapters.template_files import TemplateFiles
    ports = items_ports(sqlite3.connect(":memory:"))
    assert isinstance(ports.items, SqliteItems)
    assert isinstance(ports.templates, TemplateFiles)

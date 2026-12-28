from flare_manager.storage.database import CatalogDatabase
from flare_manager.storage.notes import create_note, delete_note, list_notes, update_note


def test_notes_crud_and_hierarchy(tmp_path):
    db = CatalogDatabase(tmp_path / "notes.db")
    try:
        root_id = create_note(db.conn, "Root", body="hello")
        child_id = create_note(db.conn, "Child", parent_id=root_id)
        update_note(db.conn, child_id, title="Renamed", body="world")
        notes = {n.id: n for n in list_notes(db.conn)}
        assert notes[root_id].title == "Root"
        assert notes[child_id].parent_id == root_id
        assert notes[child_id].title == "Renamed"
        assert notes[child_id].body == "world"
        delete_note(db.conn, root_id)  # cascades to children
        assert list_notes(db.conn) == []
    finally:
        db.close()

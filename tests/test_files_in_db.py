"""27 Nov: free hosts wipe their disk on every restart, so uploads and screenshots are kept in the database."""
from arbiter import files
from arbiter import teams as tm
from arbiter.db import DB


def test_a_file_is_kept_in_the_database_and_read_back(app):
    d = DB()
    files.put(d, "ev1/t1/a.png", b"\x89PNG one", "image/png")
    files.put(d, "ev1/t1/a.png", b"\x89PNG two", "image/png")             # saving again replaces it
    files.put(d, "ev2/t9/b.png", b"other", "image/png")
    d.commit()
    assert files.get(d, "ev1/t1/a.png") == b"\x89PNG two"
    assert files.get(d, "missing") is None and files.get(d, None) is None and files.get(d, "../etc/passwd") is None
    files.delete_event(d, "ev1")
    d.commit()
    assert files.get(d, "ev1/t1/a.png") is None and files.get(d, "ev2/t9/b.png") == b"other"
    d.close()


def test_an_older_file_on_disk_is_still_found(app):
    path = tm.upload_root() / "ev3" / "t1" / "old.png"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"from before")
    d = DB()
    assert files.get(d, "ev3/t1/old.png") == b"from before"
    d.close()
